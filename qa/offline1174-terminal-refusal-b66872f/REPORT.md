# #1138 动画能力拒绝与正常交付 Chromium 复验

两条浏览器路径在 `b66872f1a3df7ec26e9bc4cae02cb76432ecfe65` 通过。源码树 `0cbc05f1fb4e596b3c9404c2e0aeedb724b456c6`，构建树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。两次运行均使用真实 Chromium、本机 ComfyArt 后端及画布。问询由脚本提供，媒体接口在本机模拟，真实费用为零。 [Issue #1138](https://github.com/ganjmeng/ComfyArt/issues/1138) · [浏览器日志](browser.log) · [JUnit](browser.xml)

整组用时 12.61 秒。JUnit 记录附图拒绝与同会话调整用例 6.319 秒，纯文双媒体用例 5.930 秒。 [原始运行日志](browser.log) · [逐用例耗时](browser.xml)

| 验证 | 实际结果 |
| --- | --- |
| 附图与指定首尾帧、4 秒静音以及 3:4 同时保留 | 使用 #1138 完整 brief，另加明确的额外动效参考图。用户在原来的一张三题零预选卡上回答。固定的供应商模型目录中没有可执行该组合的模型，能力原因只出现于工具结果一处，页面无重复通知和 Retry 控件。应用没有打开报价卡，对模拟供应商没有发出询价或生成。画布只保留原已上传参考。 [f51 修复前实拍](before-f51-reference.png) · [修复后实拍](reference-refusal.png) · [原始请求和回执](reference-wire.json) |
| 持久化和同会话调整 | WebSocket 的 `turn_done.run` 与 SQLite 状态均为 `stopped / error:quote_route_refused`。原 run 的 Continue HTTP 409。用户在同一常规 composer 提交取消额外参考的改动，请求携带 `refs=[]`，新 run 正常结束，原 run 保持关闭。两个动作都没有新增供应商请求。 [改动后的会话](reference-adjusted-request.png) · [Continue、调整请求和两个 run](reference-wire.json) |
| 原始纯文路径 | Browser 发出的 103 字 brief 与 #1138 正文逐字一致。单张问卡三题零预选，一张整包报价 12 + 18 = 30 模拟积分。一次确认后按序发送两个本机提交，1536×2048 静帧先落图，其真实形状用于动画首尾帧。之后 4 秒静音 3:4 测试视频落图，页面未露出模型名。 [构图](01-question-composition.png) · [动效](02-question-motion.png) · [画幅](03-question-ratio.png) · [动效选择](04-motion-selected.png) · [整包报价](full-one-quote.png) · [双媒体画布](full-canvas.png) · [请求及尺寸](full-wire.json) |

在旧 `f51dc10` 的同样附图运行中，能力理由在页面出现四次，并露出重试控件。两版的 before/after 证据保留了实际请求、页面文字及运行状态。后台任务通知仍按应用原方式处理，复验核对的是会话内提示。 [旧请求记录](before-f51-reference-wire.json) · [新请求记录](reference-wire.json)

正向回放中的最终媒体是 1536×2048 合成图片和 48×64、时长 4.000 秒、无音轨的合成视频。生产生成的画风、文案清晰度、真实费用和循环效果仍待验收。 [合成视频轨道检查](ffprobe.json) · [Lovart 冻结画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [Lovart 冻结原图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png)
