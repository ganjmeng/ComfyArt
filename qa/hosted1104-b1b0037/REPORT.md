# #1104 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `d2488ea759e30229cef65159c7ead0b3e43a9843`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `b1b0037` | 6557/6588 | 26 | 5 | 202/214 | 1 |
| 同产物对照 `ac56e7d` | 6578/6604 | 26 | 0 | 215/215 | 0 |

正式源与裸主干逐项比较，新增失败 0 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47639801069) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [AI 模特冻结问询 Chromium 复现](https://github.com/ganjmeng/ComfyArt/blob/6672b675542092aee4c2a6a1032f8dd818266491/qa/ai-model-b1b0037/REPORT.md)
