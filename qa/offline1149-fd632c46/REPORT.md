# #1149 打包版本离线回放

测试提交 `fd632c4615fd23ecfe2a3fe5645f6b2f5eaafdbd`，使用 PR 自带的 `dist/`、本地 Chromium、ComfyArt 内置 loop 和真实 MCP 路由。LLM 由脚本驱动，WaveSpeed 指向本机 mock。供应商调用和实际费用均为零。

使用此前的中文 KuroBrew brief、单页长滚动首页、直接给一个方向和中英双语答案。脚本读取技能后才出题，核对实际工具返回里包含眼平视角、无高台和道具、三题按顺序的问题结构，以及直接一个方向的选项要求。截图记录脚本题目、真实问询和报价组件，以及确认后落入画布的一张纯色测试图片。 [Lovart 同 brief 基线](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/notes.txt)

| 问询卡 | 确认卡 |
| --- | --- |
| ![三题零预选问询](question.png) | ![单张 3:2 的模拟报价](quote.png) |

技能广场进入空白画布，显示技能芯片。三题均未预选并允许自填，提交答案前 mock 价格请求和生成提交均为零。确认卡只含一张锚点，点击确认后检测到一次本机 POST，模型为 `openai/gpt-image-2.6-flare/text-to-image`，带 `aspect_ratio: 3:2` 和 `resolution: 2k`，回放的 2048×1366 测试图落到画布。 [机器记录](evidence.json) · [模拟画布](mock-canvas.png)

定向 Python 套件 137 项通过，Chromium 回放通过，TypeScript 类型检查通过。真实模型能否按模板稳定生成问询和产品图，仍待对当前提交实跑验收。此前的真实图片来自主干 `84de8f33`。 [主干真实对照](https://github.com/ganjmeng/ComfyArt/blob/0e43d66a74a4851221127e917b5c1318ee7d19c8/qa/live1148-main-84de8f33/REPORT.md)
