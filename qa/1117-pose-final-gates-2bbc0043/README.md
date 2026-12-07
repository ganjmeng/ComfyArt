# #35 两条最终托管门禁

两次运行都校验构建产物树 `e9e871a0d0a012f5b330fc81fa8dc6f68115a2a6`。从 GitHub 官方产物读取运行回执，核对 SHA-256 和 ZIP CRC，并以失败测试名与主干基线逐项比对。

| 候选 | 单测 | E2E | 结论 |
| --- | --- | --- | --- |
| `2bbc0043` 精确分支 | 6,560 通过，26 跳过，5 失败 | 202 通过，12 失败 | 17 项失败与主干基线完全一致，无新增 |
| `7bc1d9c9` 同产物支持组合 | 6,581 通过，26 跳过 | 215/215 通过 | Gate 退出码 0，17 项旧失败全部消除 |

此前两条过期夹具断言均未再报错。精确分支仍受主干基线影响，组合绿灯不替代精确分支发布，也不改变第 03 镜头的效果验收状态。

[精确分支 GitHub Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47796937180) · [精确分支比对](exact/comparison.json) · [同产物 GitHub Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47797759736) · [同产物比对](same-dist/comparison.json)
