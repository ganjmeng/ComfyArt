# #37 Alex Chen LinkedIn 横幅原件

简报是面向招聘方的 Alex Chen 职业主页横幅，姓名、职位 Product Lead · AI Creative Tools，主题 AI 设计、产品增长、创意工作流，科技蓝。没有上传肖像。首次打开项目遇到升级提示时未发消息。后来通过技能选择器恢复芯片，在纯文提交后选 A/A/A，用姓名及职位加一句价值主张、抽象科技图形、面向求职招聘。 [锁定简报](https://github.com/ganjmeng/ComfyArt/issues/1116) · [首次未发消息的停点](../../911/lovart-ai-backfill/linkedin-banner/lovart-ai/stop-condition.png) · [历史问卡与原话](../../911/lovart-ai/linkedin-banner/notes-run.txt)

| 第一段方向板 | 后续已选方向 C 终稿 |
| --- | --- |
| ![三条横幅预览的原始方向板](../../911/lovart-ai/linkedin-banner/result-original.png) | ![原始方向 C JPEG](../../911/lovart-ai/linkedin-banner/final-original.jpeg) |
| GPT Image 2.6 Sunburst 生成一张 2048×1536 原件，含三条横幅预览。先停在零预选方向卡。观察窗口 2049→1979，下降 70 积分。 | 后来选择选项 A「方向 C 差异化信号」，Nano Banana 2 / Wide 生成一张 4128×1024 JPEG。观察窗口 1960→1945，下降 15 积分。 |

两段观察窗口合计下降 85 积分。1979→1960 的 19 积分发生在两个观察窗口之间，归因未知。终稿的实测比例为 4.03125:1，产品目标为 1584×396、4:1。回执锁定原始 JPEG，同时已确认旧 PNG 转存版与该 JPEG 的解码 RGB 像素一致。 [首段停在选卡](../../911/lovart-ai/linkedin-banner/question-card-2.png) · [后续选择](../../911/lovart-ai/linkedin-banner/question-card-2-selected.png) · [历史终页](../../911/lovart-ai/linkedin-banner/final-page.png)

ComfyArt #1118 当前 Draft 28708062 的标准 CI test 成功。旧 dcc46a9f 原版门禁出现批准路径停在 awaiting_confirm/not_approved 等失败。当前补丁给测试补真实确认、修正旧弹窗期望，并保留产品 1584×396 规格。当前提交的原版门禁及同简报两阶段完整回放未有已核记录。后续同提交验收仍包括方向板后等选、独立确认后出单张 4:1、干净的左下头像区、清晰的右侧文字以及纯文收尾。 [当前 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47306166897/job/144949605745) · [旧门禁](https://github.com/ganjmeng/ComfyArt/pull/1118#issuecomment-7406665021) · [规范化回执](receipt.json)

## 异简报付费历史

2026 年 11 月的 #889 旧记录为「Shaping Signals Into Action / Analytics Lead，异于 Alex Chen 求职简报」。归档 PNG 尺寸 1584×396，实付 US$0.03。原生付费旧路径已证明单张精确尺寸和头像安全区。当前简报及两段式交付仍待验证。 [历史账单](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/docs/qa/707-pilot/spend.json)

![ComfyArt 异简报历史实付 PNG](https://raw.githubusercontent.com/ganjmeng/ComfyArt/9db927553255a86a232e4efd698da977db7cac9e/docs/qa/707-pilot/linkedin-banner.png)
