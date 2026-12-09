# 原生导出画板与规格核对 · 正式 Gate

精确候选 `b914a5b535eccaa132b384fedd002f9d54c89dba`、Git 树 `ffc772e000fb85ff9cb6bfaa0ad305186376007b`、构建 `d97f6dc535852a6912faa0757e69d7127f85ca72`。GitHub 运行先验证这三项，随后在断网环境执行仓库原版 Gate。TypeScript、构建、7,028 项 Python 单测、219 项 Chromium E2E 和 470 项 Node 测试全部通过，26 项单测跳过。

相较 #1259 的 `244d7fea` 原版门禁，单测通过数增加 25，端到端和 Node 通过数一致。`0ea9c18d` 的早期验证运行在修订自然量词场景后已取消，其真实浏览器观察仍保留于红绿证据包。

独立从发布版夹具再运行最终候选。正确 ID 对应正确尺寸通过 2/2，互换后的两份真实 PNG 被正确判为不满足要求。完整「参考图是一张 2× JPG 输入」场景通过一张 1× PNG。 [发布包独立复跑](independent-replay/browser.xml) · [实际回执](independent-replay/receipt.json)

[本轮正式运行](https://github.com/ganjmeng/ComfyArt/actions/runs/48291540026) · [#1259 对照运行](https://github.com/ganjmeng/ComfyArt/actions/runs/48285635945) · [三锁](gate-pins.json) · [Issue #1260](https://github.com/ganjmeng/ComfyArt/issues/1260) · [Draft #1261](https://github.com/ganjmeng/ComfyArt/pull/1261)
