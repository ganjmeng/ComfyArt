# PULSE-84 单张 CRT 的离线验收

Issue #1135 的同一纯文 brief。Lovart 参考固定在 `88de026c` 和 `7ce1f5ac`。ComfyArt Chromium 截图来自 `939a470858f5e3fdb47f1dfdf4ffc6656b5e0380` 的打包版本。当前 PR 提交 `67615da046a02764fa44d97712e0013221bc79b3` 额外修复多角度技能的张数查询，前端打包文件相同。LLM 与 WaveSpeed 使用本机 mock，本轮费用 US$0。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/88de026c92cc15485301fb2f87313ee72e460317/911/lovart-ai/crt-interface/03b-turn1-card-top.png) · [Lovart 原图](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png)

| Lovart 问询基线 | ComfyArt 脚本问询 |
| --- | --- |
| ![Lovart CRT 问询](https://raw.githubusercontent.com/ganjmeng/ComfyArt/88de026c92cc15485301fb2f87313ee72e460317/911/lovart-ai/crt-interface/03b-turn1-card-top.png) | ![ComfyArt CRT 三题零预选问询](question.png) |

技能广场直进空白画布，一张卡合并配色、界面模块和比例。三道脚本题均允许自填，初始零预选。选择绿磷光、示波器与振荡器和 16 步音序器、4:3 后，显示一张锚点报价，确认前未提交生成。确认后只发送一次 Midjourney mock POST，包含 `aspect_ratio: 4:3`。MCP 规格、模拟下载文件及画布像素均为单张 2048×1536。画布显示的是纯色模拟文件，成片风格仍待当版真实验收。 [模拟报价](quote.png) · [模拟画布](mock-canvas.png) · [同次提交记录](evidence.json)

PR 独立版本构建及 773 项测试通过，1 项浏览器依赖检查跳过，另完成上述独立 Chromium 回放。隔离集成 `bf4d1eb` 叠加 #1147 的报价持久化和唯一扣减，789 项通过。混合报价含一张 CRT、一张 PPT 和一个视频时，确认额度为两张图，恢复回放不额外扣减。集成分支留在本地。
