# #1138 桐灯完整 brief 的 Chromium 验收

候选 `10c5982ad49ca82bfb79cec63b6170cabb57865c` 通过同一条完整 brief 的 Chromium 回放。源码树 `c5b2ab98dafb90afd1c9afa153f9b6d96638c04e`，构建树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。真实 Chromium、本机应用后端和画布参与运行。大模型问询及媒体供应商由本机夹具模拟，真实费用为零。 [Issue #1138](https://github.com/ganjmeng/ComfyArt/issues/1138) · [浏览器日志](browser.log) · [JUnit](browser.xml) · [运行脚本](test_exact_issue_brief.py)

| 验收环节 | Chromium 结果 |
| --- | --- |
| 广场入口和实际输入 | 技能直接打开 composer。送往 `/bot/chats/{cid}/send` 的 103 字中文与 Issue 锁定内容逐字一致，含末尾的「先不要出图」。HTTP 200。 [请求记录](full-wire.json) |
| 一轮三问 | 构图、动效、画幅都在同一张滚动问卡，各题进入时零预选且可填「其他」。一次提交中轴仪式、暖雾飘移、玻璃瓶反光、文字呼吸、3:4，并确认 4 秒静音、不推镜、不用品牌蓝、不指定字体。问询提交前零报价、零生成。 [构图](01-question-composition.png) · [动效](02-question-motion.png) · [画幅](03-question-ratio.png) · [动效选择](04-motion-selected.png) |
| 整包报价 | 一张卡列静帧 12、短循环 18、总计 30 模拟积分。点击一次继续生成，点击前零生成。问询回答和整包 Start 均为 HTTP 202。 [报价卡](full-one-quote.png) · [请求记录](full-wire.json) |
| 两步交付 | 应用向本机供应商按顺序提交一次静帧和一次短循环。客户端先把 1536×2048 静帧放入画布。动画随后使用该次放置回执中的形状，上传原静帧作为首尾帧。静音 3:4 短循环进入画布并在 Chromium 加载。两种媒体各一个，完成区没有模型名、第二张报价或 GIF 追问。 [完成画布](full-canvas.png) · [请求、落图回执和原图字节哈希](full-wire.json) · [合成视频](mock-silent-3-4.mp4) · [视频轨道检查](ffprobe.json) |
| 计数与授权 | 动效前和动画后的等待步骤均观测到 `cap=1`、`user_count=1`、主输出已用 `1`。关联动画依据已经确认的独立步骤获准。外部工具入口携带内部批准字段会被拒绝，供应商提交仍只有两次。 [guard 和外部入口回执](full-wire.json) |

Lovart 冻结记录显示一张真实 1536×2048 静帧及 15 积分扣费，随后出现 126 积分的动画报价，该报价未获确认。ComfyArt 此次完成问询、整包确认和两种交付的本机流程验证。右侧素材是 1536×2048 纯色图和 48×64、4 秒、无音轨的合成视频。真实供应商的画风、文案清晰度、实际费用和循环质量仍待验收。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/4d91c0f200bd4b2e50d057f57942ac849da4706f/911/lovart-ai/animated-poster/03-turn1-top.png) · [Lovart 画布与后续报价](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [Lovart 原图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png)
