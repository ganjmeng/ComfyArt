# #1099 YEBAI LAB 冻结输入与回放断言

`fixed-inputs.json` 保存 Lovart 04 截图里的完整 brief 和两张问询卡的六组实际选择。第二卡最后一项的选中值来自冻结 README。参考图选择器已跳过。方向 A 的卡片标题是「路线档案」，冻结 README 把相同原件记作「微线档案」。原档为三张不同的 2048×1152 PNG，方向卡停在零预选、未作答，没有第二阶段资产。Lovart 展示的余额由 1145 降至 1100，未观察到报价卡。[冻结 brief](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/04-turn1-result.png) · [冻结选项与原图索引](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/README.md) · [冻结落点](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png)

## 对照回放

1. 用 `BRIEF` 和 `ANSWERS` 沿正常 Chat 入口提交两轮答项，记录问询期间的生成 POST 数为零。检查第一张方向板报价显示三个单位，用户确认前无提交。确认后保存三次请求的比例、三个落地图形及通过应用 URL 下载的各自原件。三张是该 brief 的历史落点。
2. 按方向 ID 将 Ask 选项缩略图与实际落地原件 URL 一一对应。读取卡片结构中的 `preselect`、浏览器中当前 checked ID，以及各落地图形的原始 SHA-256、字节数和尺寸。`assert_frozen_stop` 检查三张不同原件、无任何参考图上传、恰好一次批准且未作答时没有终稿。保持该路径停在 Ask。
3. 第二次独立本地回放在同一卡片明确选择一个实际已落地的方向。建议选 B 以覆盖非推荐方向。仅请求一张 1:1 头像，必须有独立第二次批准且批准前零新生成。`assert_avatar` 对比真实出站 MCP 的选板 `shape id` 与 `content` 引用、仅一个上传 URL 对应的原件 SHA-256 和长度，以及最终下载 2048×2048。保持同一会话重连、刷新或执行恢复后，再读取供应商流量和画布，要求沿用四张原有图形和原提交序列。

现有 #1100 浏览器脚本位于 `/workspace/scratch/comfyart-1100-replay/harness/`。脚本的单图分支可选择 A，`assert_avatar` 的 `selected` 应直接取实际提交的方向，B 是补充覆盖输入。复用 #1096 的 `mock_ws` upload SHA-256/长度记录、`download` 原图尺寸验证和 `start_stage` 批准前提交计数。`download` 记录增加 `bytes = len(data)` 即符合本断言。`wire` 沿用其 `{event,body}`，`approved_quotes` 填已答 Start 的两个不同 `confirmation_id`，`wire_after_recovery` 与 `shapes_after_recovery` 从实际重新读取。对照板各用不同的本地模拟 PNG 字节。[#1096 离线浏览器回放](https://github.com/ganjmeng/ComfyArt/blob/2b1bb4f87936cbb2668492bdd020043cc9467909/qa/offline1096-3a03-banner/REPORT.md)

## 本地核验

在本目录执行 `PYTHONDONTWRITEBYTECODE=1 python -m unittest -v test_replay_assertions`。测试使用小型内存证据验证断言能拒绝预选、同画幅错误像素尺寸、提前出稿、错板上传、沿用旧批准、重连新增提交或重复落图。产品 Chromium、真实供应商视觉和正式签收由对应工作流验收。
