# #1092 正式候选与同产物对照

同一 Ubuntu 22.04 配方通过仅回环网络运行原版 `scripts/gate.sh --require-node`。正式候选 `cc678f3d`，对照 `4bc9eb6` 仅另含 #1160、#1162、#1164。两者的前端打包树均为 `a64edaa36018cba320c26d7f124f320f32354ef5`。

| 源码 | UNIT 通过 | UNIT 跳过 | UNIT 失败 | E2E 通过 | 原版门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516 | 26 | 5 | 202/214 | 1 |
| 正式 Draft `cc678f3d` | 6543 | 26 | 5 | 202/214 | 1 |
| 对照 `4bc9eb6` | 6564 | 26 | 0 | 215/215 | 0 |

正式候选的 17 条失败与裸主干按阶段、lane、测试名逐项相同。初次 e5 的两条 #687 测试映射遗漏在本轮通过。正式和对照均完成 458 条 Node 检查，以及 TypeScript 和 Vite 构建。真实成片、实际账务与同提交角色签署待验。

[正式作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47608522024/job/145952617865) · [对照作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47608522024/job/145952617678) · [裸主干](https://github.com/ganjmeng/ComfyArt/actions/runs/47589009523) · [正式统计](exact.json) · [对照统计](combo.json) · [主干统计](main.json)
