# #911 Reference、报价确认与停止组合

组合候选 `d90f0c18` 合入两个已各自通过门禁的候选 `3cbb5aa0` 和 `6d5565ef`，沿用 Reference 的前端 dist `3755252c…`。只在 `bot/plan_quote.py` 发现文本冲突。阈值以下，用户明确要确认时保留单次确认文案，技能本身要求每次确认时保留技能文案。总价以原格式表示估价，部分或全部未定价继续优先采用未定价提示。 [冲突处理与新增中英回归](quote-resolution.diff)

- **报价与重报 147/147。** 新增六条回归锁定中英两种确认原因、估价及部分未定价，沿用其余计费与回退定向。
- **真实 Chromium Reference 2/2。** 已关联画框中的同图仅一次引用，保留用途、顺序与备注。两张等大图单独放入画布相隔 40 px，可分别点选，单纯加入草稿时为零张。
- **真实 Chromium 确认 1/1。** 界面默认阈值 50 积分的 10 积分卡等待人工，确认前零提交，点击后 HTTP 202。一个匹配的本机模拟任务，一张画布图。画布、浏览器右键下载、明确标注的 1024² 传输图同 SHA。本图只用于传输与画布合同，真实稚拙成片看 #1213。
- 本地完全回环，新增真实供应商请求、费用或正式签收均为零。正式 Draft 保持各自提交。

| 关联参考框 | 两张参考分别可选 |
| --- | --- |
| ![真实浏览器中的参考与画框](reference-drawer-and-linked-frame.png) | ![真实浏览器中的两次独立落板](reference-two-placements.png) |

| 明确确认 | 模拟任务完成后 |
| --- | --- |
| ![原生报价确认卡](quote-confirmation.png) | ![明确标记为模拟传输的画布测试图](mock-canvas-delivery.png) |

[结构化回执](receipt.json) · [报价 JUnit](focused.xml) · [Reference JUnit](reference.xml) · [确认 JUnit](start.xml) · [官方门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47998493931)

官方原版 Gate 退出 0，6570 项 Python 单测、215 项浏览器、462 项 Node 通过。原 ZIP 经 SHA-256 与 CRC 验证，已知 17 项历史均不再出现。正式 Draft、主干和签收仍保留现有状态。 [官方回执](../911-goal-gates/47998493931-reference-shared-quote-integration.json)

## 复跑

用 `d90f0c18` 和其原 dist 的干净 checkout，依赖、浏览器路径可通过运行脚本的变量指定。两个脚本仅允许本机回环。

```sh
bash start-fixture/run.sh /path/to/ComfyArt /tmp/native-start
BOARD_LOOPBACK_C="$PWD/reference-fixture/loopback.c" \
  bash reference-fixture/reference-run.sh /path/to/ComfyArt /tmp/native-reference \
  tests/test_e2e_linked_project_reference_attachment.py \
  tests/test_e2e_project_reference_canvas_1196.py
```

报价 JUnit 覆盖 `test_plan_quote_zero_904.py`、`test_explicit_quote_1213.py`、`test_plan_quote_235.py`、`test_quote_resubmit_1144.py`、`test_requote_and_void_1027.py`、`test_brand_quote_fail_closed_1027.py`、`test_product_packaging_quote_959.py`。
