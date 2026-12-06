# #1111 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `befc01b` | 6572/6603 | 26 | 5 | 202/214 | 1 |
| 同产物对照 `5db8160` | 6593/6619 | 26 | 0 | 215/215 | 0 |

正式源与裸主干逐项比较，新增失败 0 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。对照显式调整 #1160 帧重试读取报价键的兼容接口，并保留相同前端树。 [对照定向回归](../1111-comparator-5db8160/comparator-focused-fixed.log)

[正式原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47666570573) · [同产物对照原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47668221864) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [原品上传和两次批准的 Chromium 回放](https://github.com/ganjmeng/ComfyArt/issues/1106#issuecomment-7459479165)
