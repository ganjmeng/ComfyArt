# #870 精简候选完整门禁

Ubuntu 22.04 同配方只启回环运行原版 `scripts/gate.sh hosted870minimal --require-node`，退出 0。精确候选 `8b25a9675431bec62c420cb8263806a193969558`，源码树 `953a25532fbc5662c31a45743471bfd25843cd20`，dist 树与主干相同 `74d0b8fd4e5b19d719248280999ebab5097191b7`。执行编排提交 `09776fe4e8fb92ff1a9933820e0e37d4d024a547`。 [原始作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47590661445/job/145896024076)

| 精确检出 | UNIT 通过 / 收集 | UNIT 失败 | E2E 通过 / 收集 | E2E 失败 |
| --- | ---: | ---: | ---: | ---: |
| 主干 9db9275 | 6,516 / 6,547 | 5 | 202 / 214 | 12 |
| 精简候选 8b25a967 | 6,537 / 6,563 | 0 | 215 / 215 | 0 |

两次 UNIT 都跳过 26 项，设置错误为零，TypeScript、Vite 和 462 项 Node 单测通过。精简候选只包含 #1160、#1162、#1164 的 23 条路径。三个实际 PR 的验收与主干合入后的门禁仍在 #870 跟踪。真实供应商费用为零。 [17 项失败归属](../hosted870-main-9db9275/failure-mapping.tsv) · [精简候选计数](gate-counts.json)

Actions 原始 ZIP 的 SHA-256 为 `d82757ceb59a8ab7b0354a771a575e793f1e760810857a1064c90e36d369db52`。 [门禁原始工件](https://github.com/ganjmeng/ComfyArt/actions/runs/47590661445/artifacts/15962882745)
