# KuroBrew #33 历史已绑定 B 后的 HTML 错图

精确候选 `3ebc0e9101fc45d6ef566407f94cf4dbdd914d2b`，tree `d630bb24caaace85be3a99b15e8061617b97819b`，dist `0cb30f9ce364457fe2019ba1dfae84ec100d6083`。复用原来的外部 ZIP 和旧版 A/B 成对夹具，仅复跑 A 反例。

冷重开后，实际语言请求带有同一条评审记录。已选 B 的 `image_shape_id` 与画布中归档 B 原件的实际形状 ID 一致。淘汰项 A 保留评审理由，且没有 `image_shape_id`。即使上下文已明确 B，确定性的本机规划器把完整 HTML 的刀盘图片源指向 A 时，`place_html` 仍成功放置页面，Composer 显示并保存“with your selected option B”。应用终态 `done`，`self_check: skip`。实际预览的刀盘图片是 A `589b5841…`，已选 B 原件是 `ecd2a2c9…`。[结构化回执](receipt.json) · [Chromium JUnit](browser.xml)

| 实际 Composer | 实际 390px 预览 |
| --- | --- |
| ![选 B 的真实历史与宣称使用 B 的完成句](composer-terminal.jpg) | ![网页实际仍渲染 A 的外壳照片](preview-390-english.jpg) |

浏览器、Composer、项目持久化、工具和预览均使用实际应用。模型回复由隔离的回环服务提供。供应商调用、媒体外传和费用均为零。测试 1 项通过，用时 16.47 秒。

将 [夹具改动](replay.patch) 应用于前一版 `1149-kurobrew-wrong-html-source-71c3a061` 证据包的独立副本，复用该包中的原件和离线依赖。保持原始证据包不变。

```bash
patch -p1 < /path/to/replay.patch
bash fixture/run.sh /path/to/new-output /path/to/objects.git "$REVIEW_ASSETS_CHECKOUT" -k wrong-a
```
