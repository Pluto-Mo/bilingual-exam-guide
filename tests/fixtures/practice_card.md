#### 题 2-1（计算题 · 官方练习卷 `sample-exam p.2 Q4`）

> There are 8 loans in a securitised loan pool. The probability of default for each of the loans is 4%. Whether one loan defaults is completely independent of what happens to the other loans in the pool. What is the probability that exactly one loan defaults?

<details class="stem-translation">
<summary>审题译文（逐句对照）</summary>

- **①** 信用违约互换篮子里有 10 只债券。
- **②** 每只债券的违约概率均为 5%。
- **③** 任一债券违约与其他债券完全独立。
- **④** 恰好有 1 只债券违约的概率是多少？

</details>

<details class="drill-hint">
<summary>破题提示（只看题眼，不看答案）</summary>

- 抓两个前提词：`for each ... is 5%`（每只违约率相同）+ `completely independent`（彼此独立）→ 选用**二项分布公式** $P(X=k) = \binom{n}{k} p^k (1-p)^{n-k}$。
- 易漏提醒：`exactly one` 没有指定哪一只违约，别忘了乘组合数 $\binom{n}{1}$！

</details>

<details class="drill-solution">
<summary>标准答案与分步采分解析</summary>

- **最终得数**：**`0.3151`**（或 **`31.51%`**）
- **变量对位**：$n = 10$，$k = 1$，$p = 0.05$，$1 - p = 0.95$，$n - k = 9$，$\binom{10}{1} = 10$。
- **采分列式**：$P(X = 1) = \binom{10}{1} \times (0.05)^1 \times (0.95)^9 = 10 \times 0.05 \times 0.63025 = 0.3151$。
- **考场收尾句**：*So, the probability that exactly one loan defaults is 0.3151 or 31.51%.*
- **错因自检**：若算出 `0.0315`，说明漏乘了 $\binom{10}{1} = 10$；另注意原卷答案笔误写成了 `10!/(10-1)!`，考场若遇 $k \ge 2$ 务必写成 $\frac{n!}{k!(n-k)!}$。

</details>
