# #1107 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `5522485abbd6adf5c374bde6d3849072daa66659`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `c2c0217` | 6564/6595 | 26 | 5 | 202/214 | 1 |
| 同产物对照 `8528dfa` | 6585/6611 | 26 | 0 | 215/215 | 0 |

正式源与裸主干逐项比较，新增失败 0 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

同产物对照使用单独运行 [Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47639205661)。叠加 #1160 后采用该分支的 completed 参数，正式源和前端产物保持同一提交。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47638697509) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [棚拍规格与 HTTP Continue](https://github.com/ganjmeng/ComfyArt/blob/df6936eeee0a24777ca2bd26b2280a3d29d31d54/qa/studio-model-geometry-7b91235/REPORT.md)
