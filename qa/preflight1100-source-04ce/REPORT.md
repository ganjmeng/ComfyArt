# #1100 当前候选的报价前选板回放

Chromium 固定源码 `04ce5e378c292b83d89046fe6e116a6cc8c29f0d`、整树 `ab9210688e5b7936803983d5a1495543e4b16386` 和浏览器产物 `e3b98d45348a7b7222b320075bc2f4287c257f87`。两组均提交同一「野白电台」用户 brief，浏览器选择 B，HTTP 答卡返回 202。模型替身分别向报价和最终生成提供 A 或 B。

| 模型引用 | 原件核对 | 回放 |
| --- | --- | --- |
| A | 报价和提交都使用 A，供应商替身收到 A 的 21,703 字节，SHA-256 `4ac56577f223952636160071ffa99bb7e17be89d1295b11ec44cc6a23ecba99f` | 选板保护断言预期失败，四次替身提交 |
| B | 报价和提交都使用 B，供应商替身收到 B 的 21,792 字节，SHA-256 `275beee07000008b37d4174be7d43bb30a0d66129e58e100aa3446b88e32283f` | 通过，四次替身提交 |

![选中 B 后仍使用错误 A 来源的替身回放](first/diagnostic.png)

![使用 B 来源的替身成品](selected/04-synthetic-cover.png)

用同一套 [78a 固定输入和回放脚本](../preflight1100-source-78a/REPORT.md)，传入上述三个 Git 对象、独立的空结果目录、`cover-implicit-count` 及 `first` 或 `selected`。账务与请求全在本机替身，真实费用为零。[原件字节核对](comparison.json) · [A 请求](first/evidence.json) · [B 请求](selected/evidence.json)
