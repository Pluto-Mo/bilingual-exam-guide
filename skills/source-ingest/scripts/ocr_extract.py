#!/usr/bin/env python3
"""云端 PaddleOCR 版面解析提取脚本（零第三方依赖，仅用 Python 标准库）。

用途：
  将 raw/ 下的 PDF、图片、Word、PowerPoint 通过 PaddleOCR 云端接口高保真还原为
  带页码锚点的 Markdown，输出至 output/parsed/。

配置（读取环境变量或项目根目录 .env）：
  PADDLE_OCR_TOKEN    必填。飞桨 AI Studio 访问令牌（脚本绝不打印该值）
  PADDLE_OCR_API_URL  选填。默认使用官方异步任务接口；填自建的同步 layout-parsing 地址时走旧协议
  PADDLE_OCR_MODEL    选填。默认 PaddleOCR-VL-1.5，可选 PaddleOCR-VL / PP-StructureV3

Word / PowerPoint：
  云端接口只稳定处理 PDF 和图片，所以 Office 文档先用本机 LibreOffice 转成 PDF
  （保存在 <输出目录>/_pdf/），再解析。页码锚点 p.N 指这份 PDF 的第 N 页；
  对 PPT 来说就是第 N 张幻灯片。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

OFFICIAL_JOB_URL = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
DEFAULT_MODEL = "PaddleOCR-VL-1.5"
PLACEHOLDER_TOKEN = "your_api_token_here"
INBOX_NAME = "待分类"
BLANK_PAGE = "（空白页：原文件此页没有内容）"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
OFFICE_EXTS = {".docx", ".doc", ".pptx", ".ppt"}
SUPPORTED_EXTS = {".pdf"} | IMAGE_EXTS | OFFICE_EXTS

OPTIONAL_PAYLOAD = {
    "useDocOrientationClassify": False,
    "useDocUnwarping": False,
    "useChartRecognition": True,
}
SOFFICE_CANDIDATES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/local/bin/soffice",
)


# ---------------------------------------------------------------- 配置与文件收集

def load_dotenv(env_path: Path) -> Dict[str, str]:
    """轻量读取 .env 文件，不覆盖已有环境变量。"""
    loaded: Dict[str, str] = {}
    if not env_path.is_file():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            loaded[key] = val
    return loaded


def get_config(repo_root: Path) -> Tuple[str, str, str]:
    """返回（接口地址, 令牌, 模型）。接口地址留空或仍是示例占位时使用官方异步接口。"""
    dotenv = load_dotenv(repo_root / ".env")

    def read(key: str) -> str:
        return (os.environ.get(key) or dotenv.get(key, "")).strip()

    url = read("PADDLE_OCR_API_URL")
    if not url or "your-paddleocr-endpoint" in url:
        url = OFFICIAL_JOB_URL
    return url, read("PADDLE_OCR_TOKEN"), read("PADDLE_OCR_MODEL") or DEFAULT_MODEL


def is_job_api(url: str) -> bool:
    return url.rstrip("/").endswith("/jobs")


def collect_files(target: Path) -> List[Path]:
    def wanted(p: Path) -> bool:
        # 跳过 Office 打开文档时留下的 ~$ 锁文件
        return p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and not p.name.startswith("~$")

    if target.is_file():
        return [target] if wanted(target) else []
    if not target.is_dir():
        return []
    # 待分类区里的资料还没确认类别，扫描它的上级目录时跳过；直接指定待分类区或其中的文件时照常解析
    skip_inbox = INBOX_NAME not in target.resolve().parts
    return [p for p in sorted(target.rglob("*")) if wanted(p) and not (skip_inbox and INBOX_NAME in p.parts)]


def assign_output_names(files: List[Path]) -> Dict[Path, str]:
    """给每个源文件一个互不冲突的输出名：同名时加上所在目录名区分。"""
    by_stem: Dict[str, List[Path]] = {}
    for f in files:
        by_stem.setdefault(f.stem, []).append(f)
    names: Dict[Path, str] = {}
    used: set = set()
    for f in files:
        name = f.stem if len(by_stem[f.stem]) == 1 else f"{f.parent.name}__{f.stem}"
        base, n = name, 2
        while name in used:
            name, n = f"{base}-{n}", n + 1
        used.add(name)
        names[f] = name
    return names


# ---------------------------------------------------------------- Office → PDF

def find_soffice() -> Optional[str]:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in SOFFICE_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def repack_office_zip(source: Path, target: Path) -> bool:
    """容错重写 .docx / .pptx 压缩包：忽略成员的 CRC 校验错误。

    有些导出工具写出的文档里个别图片校验和不对，Word 能打开但 LibreOffice 拒绝加载。
    """
    try:
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
            for info in src.infolist():
                with src.open(info) as member:
                    member._expected_crc = None  # 跳过校验，尽量保住内容
                    out.writestr(info.filename, member.read())
        return True
    except (zipfile.BadZipFile, OSError, AttributeError):
        return False


def convert_office_to_pdf(source: Path, pdf_path: Path, soffice: str, timeout: int = 180) -> bool:
    """用 LibreOffice 把 Office 文档转成 PDF，写到 pdf_path；失败时抛 RuntimeError。

    返回 True 表示源文件压缩包有损坏、经容错修复后才转换成功。
    """
    try:
        _soffice_convert(source, pdf_path, soffice, timeout)
        return False
    except RuntimeError:
        if source.suffix.lower() not in {".docx", ".pptx"}:
            raise
        with tempfile.TemporaryDirectory() as tmp:
            repaired = Path(tmp) / f"repaired{source.suffix.lower()}"
            if not repack_office_zip(source, repaired):
                raise
            _soffice_convert(repaired, pdf_path, soffice, timeout)
        return True


def _soffice_convert(source: Path, pdf_path: Path, soffice: str, timeout: int) -> None:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # 独立的用户配置目录：不受正在运行的 LibreOffice 窗口影响
        cmd = [
            soffice, f"-env:UserInstallation=file://{tmp}/profile", "--headless",
            "--convert-to", "pdf", "--outdir", tmp, str(source),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"LibreOffice 转换超时（{timeout} 秒）") from exc
        produced = Path(tmp) / f"{source.stem}.pdf"
        if not produced.is_file():
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["无输出"]
            raise RuntimeError(f"LibreOffice 未生成 PDF：{detail[0]}")
        shutil.move(str(produced), str(pdf_path))


# ---------------------------------------------------------------- 响应解析

def extract_pages_from_response(data: Dict[str, Any]) -> List[Tuple[int, str]]:
    """兼容飞桨 AI Studio Layout Parsing (PP-StructureV3) 及通用响应格式。"""
    pages: List[Tuple[int, str]] = []
    result = data.get("result") if isinstance(data.get("result"), dict) else data

    # 1. PaddleOCR Layout Parsing 标准格式：layoutParsingResults 列表
    layout_results = result.get("layoutParsingResults")
    if isinstance(layout_results, list):
        for idx, item in enumerate(layout_results, start=1):
            md_obj = item.get("markdown", {}) if isinstance(item, dict) else {}
            text = md_obj.get("text", "") if isinstance(md_obj, dict) else str(md_obj)
            pages.append((idx, text.strip()))
        return pages

    # 2. 通用 pages 列表格式
    raw_pages = result.get("pages")
    if isinstance(raw_pages, list):
        for idx, item in enumerate(raw_pages, start=1):
            if isinstance(item, dict):
                text = item.get("markdown") or item.get("text") or ""
                page_no = int(item.get("page", idx))
                pages.append((page_no, str(text).strip()))
            else:
                pages.append((idx, str(item).strip()))
        return pages

    # 3. 单段 markdown / text 响应
    single = result.get("markdown") or result.get("text") or ""
    if isinstance(single, dict):
        single = single.get("text", "")
    if single:
        pages.append((1, str(single).strip()))
    return pages


def _is_blank_page(item: Dict[str, Any]) -> bool:
    pruned = item.get("prunedResult")
    if not isinstance(pruned, dict):
        return False
    layout = pruned.get("layout_det_res")
    if not isinstance(layout, dict) or not isinstance(layout.get("boxes"), list):
        return False
    return not layout["boxes"] and not pruned.get("parsing_res_list")


def parse_job_jsonl(text: str) -> Tuple[List[Tuple[int, str]], Dict[str, str]]:
    """解析异步任务的 JSONL 结果：返回（连续编号的页, 图片相对路径 → 下载地址）。"""
    pages: List[Tuple[int, str]] = []
    images: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        result = json.loads(line).get("result") or {}
        for item in result.get("layoutParsingResults") or []:
            md_obj = item.get("markdown") if isinstance(item, dict) else None
            if not isinstance(md_obj, dict):
                continue
            page_text = str(md_obj.get("text") or "").strip()
            if not page_text and _is_blank_page(item):
                page_text = BLANK_PAGE  # 版面检测一个块都没找到：是空白页，不是识别失败
            pages.append((len(pages) + 1, page_text))
            for rel, url in (md_obj.get("images") or {}).items():
                if isinstance(rel, str) and isinstance(url, str):
                    images[rel] = url
    return pages, images


# ---------------------------------------------------------------- 云端调用

def _request(req: urllib.request.Request, timeout: int, attempts: int = 3) -> bytes:
    """带重试的请求：网络抖动和 5xx 重试，4xx 直接抛出。"""
    last: Exception = RuntimeError("request failed")
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
        time.sleep(2 * (attempt + 1))
    raise last


def build_multipart(fields: Dict[str, str], filename: str, content: bytes) -> Tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    chunks: List[bytes] = []
    for key, val in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{val}\r\n'.encode("utf-8"))
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode("utf-8") + content + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def submit_job(file_path: Path, api_url: str, token: str, model: str) -> str:
    fields = {"model": model, "optionalPayload": json.dumps(OPTIONAL_PAYLOAD)}
    # 上传名只保留扩展名：中文文件名在 multipart 头里容易被服务端误解析
    body, content_type = build_multipart(fields, f"upload{file_path.suffix.lower()}", file_path.read_bytes())
    req = urllib.request.Request(
        api_url, data=body, method="POST",
        headers={"Authorization": f"bearer {token}", "Content-Type": content_type},
    )
    data = json.loads(_request(req, timeout=180).decode("utf-8"))
    job_id = (data.get("data") or {}).get("jobId")
    if not job_id:
        raise RuntimeError(f"提交任务未返回 jobId：{str(data)[:200]}")
    return str(job_id)


def poll_job(job_id: str, api_url: str, token: str) -> Dict[str, Any]:
    req = urllib.request.Request(f"{api_url.rstrip('/')}/{job_id}", headers={"Authorization": f"bearer {token}"})
    return json.loads(_request(req, timeout=60).decode("utf-8")).get("data") or {}


def download_images(images: Dict[str, str], assets_dir: Path) -> int:
    saved = 0
    root = assets_dir.resolve()
    for rel, url in images.items():
        target = (assets_dir / rel).resolve()
        if root not in target.parents:
            continue  # 不信任服务端给的路径：拒绝写到资源目录之外
        try:
            content = _request(urllib.request.Request(url), timeout=60)
        except Exception:  # noqa: BLE001
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        saved += 1
    return saved


def call_paddle_ocr(file_path: Path, api_url: str, token: str, timeout: int = 180) -> List[Tuple[int, str]]:
    """旧协议：自建的同步 layout-parsing 接口，一次请求返回全部页面。"""
    file_b64 = base64.b64encode(file_path.read_bytes()).decode("ascii")
    payload = json.dumps({
        "file": file_b64,
        "fileType": 0 if file_path.suffix.lower() == ".pdf" else 1,
        **OPTIONAL_PAYLOAD,
    }).encode("utf-8")
    req = urllib.request.Request(
        api_url, data=payload, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"token {token}"},
    )
    return extract_pages_from_response(json.loads(_request(req, timeout=timeout).decode("utf-8")))


# ---------------------------------------------------------------- 输出

def render_markdown(source_name: str, pages: List[Tuple[int, str]], converted_pdf: str = "") -> str:
    blocks = [
        "---",
        f"source: {source_name}",
        "extracted_by: paddleocr-cloud",
        f"pages: {len(pages)}",
    ]
    if converted_pdf:
        blocks.append(f"page_numbers_refer_to: {converted_pdf}")
    blocks += ["---", ""]
    for page_no, text in pages:
        blocks.append(f"<!-- source: {source_name} | p.{page_no} -->")
        blocks.append(f"## Page {page_no}")
        blocks.append("")
        blocks.append(text if text else "⚠️ 本页未识别到文本内容，请核对原文件。")
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def relink_images(text: str, images: Dict[str, str], assets_name: str) -> str:
    for rel in images:
        text = text.replace(f'"{rel}"', f'"{assets_name}/{rel}"').replace(f"({rel})", f"({assets_name}/{rel})")
    return text


def write_result(out_dir: Path, name: str, source: Path, pages: List[Tuple[int, str]],
                 images: Dict[str, str], converted_pdf: str) -> str:
    assets_name = f"{name}.assets"
    saved = download_images(images, out_dir / assets_name) if images else 0
    if saved:
        pages = [(no, relink_images(text, images, assets_name)) for no, text in pages]
    (out_dir / f"{name}.md").write_text(render_markdown(source.name, pages, converted_pdf), encoding="utf-8")
    extra = f", {saved} 张图" if saved else ""
    return f"[ok] {source} -> {out_dir / (name + '.md')} ({len(pages)} pages{extra})"


# ---------------------------------------------------------------- 主流程

def main() -> int:
    parser = argparse.ArgumentParser(description="云端 PaddleOCR 高保真提取工具（PDF / 图片 / Word / PowerPoint）")
    parser.add_argument("target", help="待处理的文件或目录（如 raw/past-exams）")
    parser.add_argument("--out", default="output/parsed", help="Markdown 输出目录（默认 output/parsed）")
    parser.add_argument("--dry-run", action="store_true", help="只检查配置与待处理文件，不发起请求")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的同名输出文件")
    parser.add_argument("--timeout", type=int, default=900, help="等待云端解析完成的总时限，秒（默认 900）")
    args = parser.parse_args()

    api_url, token, model = get_config(Path.cwd())
    files = collect_files(Path(args.target))
    names = assign_output_names(files)
    token_ok = bool(token and token != PLACEHOLDER_TOKEN)
    soffice = find_soffice()
    office_files = [f for f in files if f.suffix.lower() in OFFICE_EXTS]

    if args.dry_run:
        summary = {
            "paddle_ocr_token_configured": token_ok,
            "endpoint": "official-async-jobs" if api_url == OFFICIAL_JOB_URL else "custom",
            "model": model,
            "libreoffice_available": bool(soffice),
            "office_files_need_libreoffice": len(office_files),
            "files_found": [str(f) for f in files],
            "output_dir": args.out,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if token_ok and (soffice or not office_files) else 1

    if not token_ok:
        print("错误：尚未配置云端 PaddleOCR。请复制 .env.example 为 .env 并填入 PADDLE_OCR_TOKEN。", file=sys.stderr)
        return 2
    if not files:
        print(f"未在 {args.target} 中找到支持的文件（PDF / 图片 / Word / PowerPoint）。", file=sys.stderr)
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    # 待解析队列：（源文件, 输出名, 实际上传的文件, 转换出的 PDF 相对路径）
    queue: List[Tuple[Path, str, Path, str]] = []

    for src in files:
        name = names[src]
        if (out_dir / f"{name}.md").exists() and not args.force:
            print(f"[skip] 已存在：{out_dir / (name + '.md')}（加 --force 可重新提取）")
            continue
        if src.suffix.lower() not in OFFICE_EXTS:
            queue.append((src, name, src, ""))
            continue
        if not soffice:
            print(
                f"[err] {src}: 需要 LibreOffice 把 Office 文档转成 PDF。"
                "请安装 LibreOffice（macOS：brew install --cask libreoffice），或手动另存为 PDF 后放入 raw/。",
                file=sys.stderr,
            )
            failed += 1
            continue
        pdf_path = out_dir / "_pdf" / f"{name}.pdf"
        try:
            if convert_office_to_pdf(src, pdf_path, soffice):
                print(f"[warn] {src}: 文件压缩包有损坏，已容错修复后转换，个别图片可能缺失，请对照原文件", flush=True)
        except RuntimeError as exc:
            print(f"[err] {src}: {exc}", file=sys.stderr)
            failed += 1
            continue
        queue.append((src, name, pdf_path, f"_pdf/{name}.pdf"))

    if not is_job_api(api_url):
        for src, name, upload, converted in queue:
            try:
                pages = call_paddle_ocr(upload, api_url, token)
                if not pages:
                    raise RuntimeError("未解析出页面内容")
                print(write_result(out_dir, name, src, pages, {}, converted))
            except Exception as exc:  # noqa: BLE001
                print(f"[err] {src}: {exc}", file=sys.stderr)
                failed += 1
        return 1 if failed else 0

    # 异步接口：先全部提交，再统一轮询，多份文件在云端并行排队
    pending: Dict[str, Tuple[Path, str, str]] = {}
    for src, name, upload, converted in queue:
        try:
            pending[submit_job(upload, api_url, token, model)] = (src, name, converted)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            print(f"[err] {src}: 提交失败 HTTP {exc.code} {detail}", file=sys.stderr)
            failed += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[err] {src}: 提交失败 {exc}", file=sys.stderr)
            failed += 1

    deadline = time.time() + args.timeout
    while pending and time.time() < deadline:
        for job_id in list(pending):
            src, name, converted = pending[job_id]
            try:
                data = poll_job(job_id, api_url, token)
            except Exception:  # noqa: BLE001
                continue  # 单次轮询失败不算任务失败，下一轮再问
            state = data.get("state")
            if state == "failed":
                print(f"[err] {src}: 云端解析失败：{data.get('errorMsg') or '未说明原因'}", file=sys.stderr)
                failed += 1
                del pending[job_id]
            elif state == "done":
                del pending[job_id]
                try:
                    json_url = (data.get("resultUrl") or {}).get("jsonUrl") or ""
                    text = _request(urllib.request.Request(json_url), timeout=120).decode("utf-8")
                    pages, images = parse_job_jsonl(text)
                    if not pages:
                        raise RuntimeError("未解析出页面内容")
                    print(write_result(out_dir, name, src, pages, images, converted), flush=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"[err] {src}: 读取结果失败 {exc}", file=sys.stderr)
                    failed += 1
        if pending:
            time.sleep(5)

    for job_id, (src, _name, _converted) in pending.items():
        print(f"[err] {src}: 等待 {args.timeout} 秒后云端仍未完成（任务号 {job_id}），稍后重跑本命令即可重试", file=sys.stderr)
        failed += 1

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
