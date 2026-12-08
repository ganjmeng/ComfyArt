# #1178 白底字标回归修复

现有候选 `a405134588b0aaa0e4bc15a99b120cdf3508066e` 的后续提交为 `1d542a87bbbdab75a04fcbef8bee919be94c435c`，tree `6f98417db251bdb6d459e8c58bd751fa15b67ad9`。承载物解析遇到背景、底板或画布后紧邻的灯光及边框修饰时，保留其主名词。修饰语前的真实复合承载物 `background tile` 保有原来的分流。

| 对照 | 原候选 | 修复提交 |
|---|---|---|
| 白底独立字标，聚光灯下 | Flare | Recraft V3 |
| 白底独立字标，细黑色边框 | Flare | Recraft V3 |
| 聚光灯下黑色背景砖表面的字标 | Flare | Flare |
| 冻结 KuroBrew 产品摄影，锁定 2048 × 1366、3:2 | Flare / 2k | Flare / 2k |
| 冻结 KuroBrew 产品摄影，无画幅锁 | Flare | Flare |
| 独立普通白底字标 | Recraft V3 | Recraft V3 |

- 现有用例加入两个独立字标反例和一个实体承载物对照。源码修复前两项失败且实体对照通过，修复后 381 项定向回归通过。JUnit 保存在 `fix-red.xml` 和 `fix-green.xml`。
- `fixed-candidate.json` 记录修复后精确提交的 11 案。与原候选逐案对照，变更仅出现在两个新增白底反例，两条路径均转为 Recraft V3。JSON 来源为实际 `quote_route` 和 MCP 生成 handler，浏览器转接使用本地替身、socket 被阻断，实际供应商调用为 0。
- 独立审查中已有的 `model: "auto"` 转接和长描述软换行继续保留各自回执。

复跑纯路由探针时，从任意一个对应 Git checkout 根目录运行 `python /path/to/relay_review.py`。冻结的 `planner-prompt.json` 应与原归档结构一致，位于回放脚本目录的上一级。运行单测可用 `pytest tests/test_auto_logo_route_1148.py`。
