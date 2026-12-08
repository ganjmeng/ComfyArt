# #1215 布艺拼贴的原生报价回测

ComfyArt 主干 `9db92755` 通过正常市场 Try 将冻结简报送入带布艺拼贴 chip 的 Composer，零参考。独立测试账户经已有设置将确认线设为 0，用相同产品 UI 显示每次确认。冻结风格在原文中明确为手工桌面。

实际 WaveSpeed 报价 GPT Image 2.6 Flare，单张、1:1、1k、US$0.045，预期 1024×1024。原生卡显示 5 积分，点击取消返回 HTTP 202，回合退出为 `user_stop:quote_declined`。目录与询价之外的供应商网络调用均禁止。本轮零生成、零媒体上传、零外部 LLM 请求，纯报价回测未读取供应商余额。 [脱敏回执](receipt.json) · [供应商路径](supplier-ledger.jsonl) · [原生 Chromium](browser.xml)

![原生布艺拼贴真实报价](02-official-native-quote.png)

![取消后画布为空](03-native-cancel-empty-canvas.png)
