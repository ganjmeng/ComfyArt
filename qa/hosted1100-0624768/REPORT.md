# #1100 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `0624768` | 6665/6696 | 26 | 5 | 252/264 | 1 |
| 同产物对照 `5a06757` | 6686/6712 | 26 | 0 | 265/265 | 0 |

正式源与裸主干逐项比较，新增失败 0 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47631573024) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [选板与 Continue Chromium 复现](../selected1100-0624768/REPORT.md)
