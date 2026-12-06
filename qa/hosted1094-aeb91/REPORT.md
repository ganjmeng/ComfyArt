# #1094 正式候选与同产物对照

两组均使用托管 Ubuntu 22.04、仅回环网络和原版 `scripts/gate.sh --require-node`。正式候选 `aeb91a66` 与只叠加 #1160、#1162、#1164 的对照 `7a21a71` 使用相同前端打包树 `18f2e3790ab501a9063e87b897fddda5fb7b6a28`。

| 源码 | UNIT 通过 | UNIT 跳过 | UNIT 失败 | E2E 通过 | 原门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516 | 26 | 5 | 202/214 | 1 |
| 正式 Draft `aeb91a66` | 6550 | 26 | 5 | 202/214 | 1 |
| 同产物对照 `7a21a71` | 6571 | 26 | 0 | 215/215 | 0 |

正式候选的 17 条失败与裸主干按阶段、lane 和测试名逐项相同。两组均通过 TypeScript、Vite 和 462 条 Node 检查。业务用例可按冻结照片重放，真实模型、真实成片、实际账务和同提交签署待验。

[正式作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47609738912/job/145956435421) · [对照作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47609738912/job/145956435245) · [正式统计](exact.json) · [对照统计](combo.json) · [主干统计](main.json) · [图像和问询回放](../offline1094-aeb91-logo/REPORT.md)
