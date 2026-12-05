# #1138 动态海报整包能力预检与回执归属

提交 `f51dc101d764015b0ba27b4ce44fcf314ad47dcf`，源码树 `b52eed74ba4d87de9f52b83baac9ff2508b2547c`，`dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。128 项定向测试通过。以下浏览器、供应商和账本测试使用本机夹具，真实费用为零。 [定向测试](followup-integrated.log) · [托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47584554208/job/145876439006)

## 额外动效参考图

真实 Chromium 提交「桐灯 TONG」原文加一句「附图只用于额外动效参考」，并挂一张 96×96 合成参考图。回答三项零预选问询后，应用尝试打包文本静帧与保留同一首尾帧、4 秒、3:4、静音以及额外参考图的动画。确定该组合不可用后，候选不发价格或生成请求，不显示确认卡，也不说已经交付。报错内容说明现有动画模型无法同时保留所选帧、额外参考素材和设置。 [实际输入、问询及请求](reference-wire.json) · [修复后截图](reference-refusal.png) · [浏览器日志](candidate-browser.log)

同样的浏览器和目录夹具在 `0c3fa5f` 会先询价静帧一次，随后显示笼统的获取报价失败。该提交已含等待回执修复，尚无报价预检改动。修复后的页面仍在工具结果、对话正文、错误卡和通知重复显示同一句能力说明，错误卡仍有重试。 [修复前原始请求](baseline-wire.json) · [修复前截图](baseline-refusal.png) · [修复前日志](baseline-browser.log)

托管 ACP 使用同一份覆盖 31 个已登记图生视频模型的冻结目录，独立中英文正反例及 SQLite 对照。不可用套餐的价格调用从每次一条降为零，报价卡、提交和用量记录皆为零。可用套餐仍显示一张两行卡，普通独立动效仍走原单工具确认。 [原候选](10c5982-acp-preflight.jsonl) · [独立实施提交](204e8c4-acp-preflight.jsonl) · [整合提交](followup-acp-f51dc10.jsonl) · [复跑脚本](acp-preflight-probe.py)

真实 WaveSpeed 目录只读 GET 于 2026-12-05 23:45:38 UTC 返回 HTTP 200 和 1,198 个模型，31 个已登记图生视频模型中匹配 30。组合请求对其中 17 个首先缺 `reference_images`，对另外 13 个首先缺 `last_image`。实际共享路由选不出保留组合的模型。目录读取未发询价、上传或生成。 [脱敏能力结果与原始目录哈希](live-summary.json)

## 原始文本 brief 回归

逐字提交冻结的 103 字中文、一次零预选三问、一次两行报价确认，候选通过两次有序模拟提交，实际 1536×2048 静帧和 4 秒、3:4、静音短循环均放入画布。首尾帧用同一落图且主产物计数保持 1。Lovart 冻结左侧仍是 1536×2048 真静帧、历史 15 积分，126 积分短循环报价未确认。真实右侧视觉与账务待验。 [原始 brief 请求及画布回执](full-wire.json) · [一次确认卡](full-one-quote.png) · [模拟双交付](full-canvas.png) · [完整浏览器日志](positive-browser.log) · [Lovart 冻结画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png)

## 等待回执

真实 MCP HTTP 回归让旧轮次的专用 `wait_generation` 在新轮次创建后收到浏览器回执。修复前复现错误写入新轮次摘要。现在旧调用收到原始结果，新轮次的摘要、使用计数和退款集合不变。同轮退款仍冲减一次，重复回执不会再次冲减。 [改前失败日志](wait-ownership-before.log) · [改后相关 69 项](wait-ownership-after.log)
