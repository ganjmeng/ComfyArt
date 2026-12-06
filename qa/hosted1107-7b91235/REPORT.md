# #1107 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `5522485abbd6adf5c374bde6d3849072daa66659`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `7b91235` | 6542/6588 | 26 | 20 | 202/214 | 1 |
| 同产物对照 `ab1768c` | 6562/6604 | 26 | 16 | 215/215 | 1 |

正式源与裸主干逐项比较，新增失败 15 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47637715423) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [棚拍规格与 HTTP Continue](https://github.com/ganjmeng/ComfyArt/blob/df6936eeee0a24777ca2bd26b2280a3d29d31d54/qa/studio-model-geometry-7b91235/REPORT.md)

此历史提交的 15 项新增失败均来自比例作用域。旧基线叠加 #1160 后额外出现一项诊断对照错误，原因是该修复已经改用 `completed` 参数。本次正式源码仍使用它原有的辅助函数签名，后续对照只适配叠加的签名。调整后的对照 `8528dfaf` 已通过本地的 691 项 Continue 与比例定向测试。 [对照 JUnit](8528d-http.xml)
