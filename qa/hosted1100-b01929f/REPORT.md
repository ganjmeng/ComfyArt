# #1100 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `e3b98d45348a7b7222b320075bc2f4287c257f87`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `b01929f` | 6611/6643 | 26 | 6 | 252/264 | 1 |
| 同产物对照 `c5bba2c` | 6617/6659 | 26 | 16 | 265/265 | 1 |

正式源与裸主干逐项比较，新增失败 1 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47623328736) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [Continue 浏览器及 HTTP 复现](../offline1100-b019-continue/REPORT.md) · [报价前错误选板反例](../preflight1100-source-b019/REPORT.md)

正式源新增的一项是旧测试上下文缺少额度字段。对照的 16 项中，15 项来自报价结果参数与 #1160 版本不兼容，另 1 项同正式源。后续 `04ce5e3` 修复两处，在正式源的 28 个、同产物对照的 31 个相关用例通过。 [后续复演](../offline1100-04ce-continue/REPORT.md)
