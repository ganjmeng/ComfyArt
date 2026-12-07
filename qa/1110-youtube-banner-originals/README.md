# #29 Loomi Studio YouTube 横幅归档

冻结简报是明亮活泼的 Loomi Studio 频道横幅，内容为 AI 绘画教程与创意工作流，每周二、周五更新，没有上传品牌图。两边复用答项 A/A/A → A/A。先看三方向板，保留三行文字并采用纯图形，随后选「品牌主导·大留白」「精确排版」。ComfyArt 历史回放从应用侧栏技能广场进入 `youtube-channel-banner` 卡的「Try」，直接到空画布和带技能 chip 的 Local Agent 输入框，没有技能旧弹窗。首发文字不带 refs。 [锁定简报](https://github.com/ganjmeng/ComfyArt/issues/1105) · [Lovart 完整答项](../../911/lovart-ai/youtube-channel-banner/notes.txt) · [应用入口复跑源码](../youtube-banner-inferred-f95a4c4/replay/replay.py)

| 历史 Lovart 实付 | ComfyArt 原生本机回放 |
| --- | --- |
| 项目 `2vof1ou4ub5s` 的三方向板与无字底图各为 2048×1152 PNG。余额在首卡、方向板、无字底图阶段各减 15，合计 45 积分。停在 `Code ready` 与 Agent Plus 继续按钮，未交付文字终稿。 | 两次原生 Start 均返回 202。第一张报价只列一个方向板，等待选向时本机仅收到一张图的提交。第二次确认后，底图请求引用已落图的方向板，一次上传与该板原件逐字节一致。两张图像响应使用 Lovart 原件的固定字节，扣费为零。 |

| Lovart 三方向实付原件 | Lovart 选定方向的无字底图 | ComfyArt 本地原生排版终稿 |
| --- | --- | --- |
| ![Lovart 2048×1152 三方向板](../../911/lovart-ai/youtube-channel-banner/step-1-original.png) | ![Lovart 2048×1152 无字底图](../../911/lovart-ai/youtube-channel-banner/step-2-original.png) | ![ComfyArt 2560×1440 本机排版 PNG](../youtube-banner-833169d/lossless-rgb/06-final.png) |

最初的 `833169d` 回放需去掉 PNG 辅助元数据，像素保持相同。后续 `f95a4c4` 使用原始 PNG，显式与省略 `banner_stage` 两个分支均通过。方向卡的三个预览源于同一已落图回执，实际解码通过。生产 `compose_banner_text` 在本机把「Loomi Studio」「AI 绘画教程 · 创意工作流」「每周二 / 周五更新」合到无字底图。两次新回放下载和原公开终稿逐字节一致。 [原字节回放](../youtube-banner-inferred-f95a4c4/REPORT.md) · [省略阶段字段的原生画布](../youtube-banner-inferred-f95a4c4/implicit-board/05-final-canvas.png)

终稿实际为 2560×1440。基于原始底图的独立像素差共有 24,236 个改变点，边界 `[820,615,1347,818]`，落在严格安全区 `[642,551,1918,889]` 内。右侧原生结论覆盖广场入口、两次确认、方向暂停、底图引用和本机排版，报价中的 9 和 11 积分是本机替身值。#1110 正式头 `69f90577` 仍为 Draft，真实供应商验收和同提交签收待完成。 [正式 PR](https://github.com/ganjmeng/ComfyArt/pull/1110) · [原版门禁记录](https://github.com/ganjmeng/ComfyArt/blob/46ed0f3bda604b3c2f7966670fd12368886477dc/qa/hosted1110-69f9057/REPORT.md) · [规范化回执](receipt.json)
