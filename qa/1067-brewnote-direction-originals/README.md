# #10 BrewNote 萃记的历史付费方向板

两边使用同一份手冲咖啡记录应用简报，无现成线框或品牌素材。Lovart 确认 iOS 优先、纸质器物感、方向板及核心页验证，然后确认首页、豆单、详情、手冲计时及五态。画布从左到右为纸票档案、冲煮仪表台、器物手作，选向卡顺序为 A→第二张、B→第一张、C→第三张。选向未提交。ComfyArt 的完整付费答项载荷未公开，A/B 签收和后来零费补齐的问询流程分别归档。 [锁定简报](https://github.com/ganjmeng/ComfyArt/issues/1066) · [Lovart 原项目](https://www.lovart.ai/canvas?projectId=2xmuywtn514w) · [历史选向画布](../../911/mobile-app-visual-design-lovart/10-stage1-boards-canvas.png)

| Lovart 方向板，2048×1152 | ComfyArt 已签收方向板，2560×1440 |
| --- | --- |
| ![Lovart 纸票档案](../../911/mobile-app-visual-design-lovart/original-01-paper-ticket.png) | ![ComfyArt A 手账纸感](right-accepted-a-110512b88740.png) |
| ![Lovart 冲煮仪表台](../../911/mobile-app-visual-design-lovart/original-02-brew-dashboard.png) | ![ComfyArt B 陶土极简](right-accepted-b-59e986f0a8dc.png) |

![Lovart 第三张方向板，器物手作](../../911/mobile-app-visual-design-lovart/original-03-handcrafted-tools.png)

同一简报下，两侧的方向字母各有含义。Lovart 纸票档案用细线与墨蓝入口组织目录，冲煮仪表台有独立深色计时屏，器物手作加入壶、滤杯和器具线稿。ComfyArt 手账纸感把计时曲线和风味评分分配到独立屏，陶土极简让产品细节、计时与五态示例有更明确的留白和分区。右侧两种都偏暖纸色，左侧在暗色环境与仪表密度上的跨度更大。历史 A/B 合格，原第三张 C 因路由到 Logo 模型而被拒收。已签收范围止于方向板和问询链，未进入付费核心页深化。 [付费核对与拒收原因](https://github.com/ganjmeng/ComfyArt/pull/1067#issuecomment-7356794221) · [最终设计复核](https://github.com/ganjmeng/ComfyArt/pull/1067#issuecomment-7367273551)

Lovart 实付 45 积分。ComfyArt 历史三笔合计 US$0.23，签收的 A/B 各 US$0.09，拒收的 C 为 US$0.05。最终回归用零费方式验证独立的 IA 与五态确认、零预选、可自填和模型路由修复，保留原来两张签收图。左图来自原画布逐张下载，右图以历史签收的两个 WaveSpeed 任务 ID 只读查询并下载返回的 PNG。历史 QA 记录没有公布右侧文件 SHA-256，因此此次验证对应任务 ID、PNG 原字节及其新计算的指纹。取回期间没有新生成或费用。 [零费复测截图](../pr1067-760d72db/04-turn2-ia-card-760d72db.png) · [产品终签](https://github.com/ganjmeng/ComfyArt/pull/1067#issuecomment-7367047315) · [门禁与合入](https://github.com/ganjmeng/ComfyArt/pull/1067#issuecomment-7367277116) · [结构化回执](receipt.json)
