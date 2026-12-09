# #1262 原生改字交付的正式离线 Gate

[GitHub Actions 48300147097](https://github.com/ganjmeng/ComfyArt/actions/runs/48300147097) 对 `71c3a061f1344e4110355b38df0807856865094a` 运行正式离线 Gate。源码树为 `30bdea58385f5dac8c2b9e54072a0bdaa0fb669d`，构建树为 `0cb30f9ce364457fe2019ba1dfae84ec100d6083`。

7,043 项单测通过，26 项跳过，220 项 Chromium E2E 和 470 项 Node 测试通过。类型检查和构建通过。50,298 字节的原 ZIP 校验值为 `4c23ac4320b5d15020fc4eabac41274aab10d3369aa8904777c9b8ffdab2bc3e`，25 条 CRC 均通过。 [官方分组回执](gate.receipt.json)

同一 Git 对象的本机 256 项定向测试通过，另有 49 项预算循环和双语测试通过。独立预算回放使用默认重试，1 项 Node 专用测试留给完整 Gate。 [本机定向回执](implementation-evidence.json) · [预算循环与文案复跑](independent-budget-locale.receipt.json)

[真实 SONA 与野白双画板的五场景截图、源图索引和复跑](https://github.com/ganjmeng/ComfyArt/tree/d07dedbb7646bd8b6aedefcf5d0bee54c65c305d/qa/1262-named-text-guard-71c3a061)
