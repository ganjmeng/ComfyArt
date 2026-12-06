# #1110 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `b02f447fb6f603830b250d8f7a8b602c765ec45d`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `69f9057` | 6588/6620 | 26 | 6 | 202/214 | 1 |
| 同产物对照 `5406c4d` | 6610/6636 | 26 | 0 | 215/215 | 0 |

正式源与裸主干逐项比较，新增失败 1 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

额外失败是 Claude Code 的英语付费护栏替身回放，期望 4 次提交、观测到 5 次。该测试、护栏和 Claude Code 适配均与裸主干相同。本次对照通过，差异仍按未归因项保留。 [失败日志](paid-guard-replay.log)

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47664083425) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [两张 Lovart 原始 PNG 与三缩略图的 Chromium 回放](https://github.com/ganjmeng/ComfyArt/issues/1105#issuecomment-7456405145)
