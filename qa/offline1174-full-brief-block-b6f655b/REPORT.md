# #1138 桐灯完整 brief 的 Chromium 验收

候选提交 `b6f655bbef1293eaa87778a9ea948daf983251b9`，源码树 `1e7d9d3d4d6b6054a2e710d65df181529914b84e`，`dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。本次使用真实 Chromium、应用后端和画布，LLM 出题和供应商输出由本机夹具提供。浏览器离线，真实扣费 $0。 [Issue #1138](https://github.com/ganjmeng/ComfyArt/issues/1138) · [运行脚本](test_exact_issue_brief.py)

实际发送的中文逐字等于 Issue 锁定内容，包括末尾的「先不要出图」。广场直接进入技能 composer。问卡包含构图、动效和画幅，全题无预选并接受自定义。三题同一次提交，选择 A、A+B+C+E、A。E 回复同意 4 秒静音循环、不推镜、不用品牌蓝、不固定字体。回答前供应商零报价、零生成。 [构图](01-question-composition.png) · [动效](02-question-motion.png) · [画幅](03-question-ratio.png) · [动效答案](04-motion-selected.png)

一次整包确认卡显示静帧 12、短循环 18、总计 30 模拟积分。确认前零生成。确认后合成 1536×2048 静帧进入真实画布。动画工具获得该次落图的真实画布形状，随后 MCP 付费 guard 的总上限仍为 1，并在供应商请求前拦截动画。用户 brief 的「做一张竖版动态海报」被解读为整回合的付费次数。已确认报价的两步共用这一个名额，静帧已占满。三次完整 brief 重现该阻塞，最终通过条件仍是同次确认后观察到两次有序提交，以及静帧和视频均上画布。 [整包报价](full-one-quote.png) · [停止后的画布](full-canvas-stopped.png) · [实际请求和 MCP 回执](full-wire-stopped.json) · [Chromium 日志](browser.log)

Lovart 冻结记录显示真实 1536×2048 静帧消耗 15 分。后续 126 分短循环报价尚未确认。此次 ComfyArt 本机回放用了合成静帧，生产画风和循环视觉质量仍待验收。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/4d91c0f200bd4b2e50d057f57942ac849da4706f/911/lovart-ai/animated-poster/03-turn1-top.png) · [Lovart 画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [Lovart 原图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png)
