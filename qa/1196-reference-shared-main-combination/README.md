# #1196 Reference 交接与历史 Gate 修复

独立组合 `e69d97790012ccbf0b48bba10276fe59922a0ea8` 来自 #1196 当前 `22078216` 与先前通过 #870 门禁的三条共享修复 #1160、#1162、#1164。组合树 `0fd69f84c1e206d9919703e33ea3e5c7bcd24631`，沿用 #1196 的 dist 树 `17a5f5b13544c17cf9b08c76a01599a3448fdc1b`。唯一需要手动整合的冲突是语言文案测试。两边对参考图序号和扣费未知的逐字检查以及原有语言哈希都保留。

在 Chromium 和只允许回环的环境中，#940 中英两条、Reference 中英顺序两条、技能广场交接一条和语言哈希一条均通过。#1196 正式 Draft 仍在自己的提交上，精确 Gate 的 17 项历史失败和 0 项新增失败按原回执留档。 [本机 JUnit](browser.xml) · [官方并行组合 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47983999311) · [#1196 历史精确回执](../911-goal-gates/47980730024-exact.receipt.json)

组合的官方原版 Gate 退出 0。Python 单测 6544 项通过、26 项跳过，浏览器 E2E 215/215，Node 单测 462 项，TypeScript 和构建通过。与原主干基线逐条对照，17 项历史失败全部消失，新增 0 项。官方 ZIP 的 SHA-256、CRC、运行源码、树和 dist 指纹已核对。 [官方制品回执](../911-goal-gates/47983999311-reference-shared-exact.public.json)

![组合候选原生参考抽屉，测试图片与用途顺序](marketplace-reference-drawer.png)
