# #1100 原版门禁与同产物对照

Ubuntu 22.04 在安装依赖后，以仅本机回环网络运行原版 `scripts/gate.sh --require-node`。对照源码叠加 #1160、#1162、#1164 三项主干修复。两个源码均使用前端树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | UNIT 失败 | E2E 通过/收集 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516/6547 | 26 | 5 | 202/214 | 1 |
| 正式源 `06e8233` | 6637/6668 | 26 | 5 | 252/264 | 1 |
| 同产物对照 `56c4fe5` | 6657/6684 | 26 | 1 | 265/265 | 1 |

正式源与裸主干逐项比较，新增失败 0 项，继承失败 17 项，旧失败已通过 0 项。正式源 TypeScript 通过、Vite 通过、Node 462 项。对照 TypeScript 通过、Vite 通过、Node 462 项。

[Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47629140980) · [正式结果](exact.json) · [对照结果](combo.json) · [差异清单](failure-comparison.json) · [源码与前端树](pins.json) · [选板与 Continue Chromium 复现](../selected1100-06e8233/REPORT.md)

同产物对照的唯一失败是 `test_agent_regression[15-timeout-retry-zh]`。夹具预期两次故障超时，固定的 0.3 秒阈值又中止了一次已返回 200 的正常响应，替身脚本随后耗尽。相同对照提交与回环网络下，串行重跑该用例的中英文两版各三次，六次通过。完整对照退出码仍保留为 1。 [三轮原样重测](comparison-timeout-recheck.log) · [最后一轮 JUnit](comparison-timeout-3.xml)

同产物对照合并 #1160 时在 `bot/local_llm.py` 保留普通单图授权与受保护选板的两套现有条件。对照合并记录的 blob 与 SHA-256 随源码固定点保存。
