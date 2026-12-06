# Studio Model 服装来源门禁 · #1101 / #1107

隔离验证提交 `c1da734938711681c4e6eecc6fbbe21de0f3ffd6` 的打包 ComfyArt。四条真实 Chromium 回放共用同一份 Lovart brief，使用本机模型和图像供应商替身。真实供应商请求与费用均为零。 [打包指纹](checkout-provenance.json) · [逐例结果](cases.tsv) · [固定 brief 与复现](replay/README.md) · [31975d 原始流程和 Lovart 对照](https://github.com/ganjmeng/ComfyArt/blob/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/REPORT.md)

| 真实 Chromium 情形 | 31975d 同 brief 证据 | c1da734 结果 |
| --- | --- | --- |
| 缺服装原图，模型直接提案 | 显示 9 积分报价，确认后发出一条无参考文生图。 [旧报价](https://raw.githubusercontent.com/ganjmeng/ComfyArt/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/cases/missing-garment/03-quote.png) | 提示在当前消息附上一张主参考图。费用卡、询价、图像提交、上传均为零。 [新提示](cases/missing-garment/05-refused-before-price.png) · [记录](cases/missing-garment/requests.json) |
| 已上传服装并回答两张问询卡，模型报价漏掉引用 | 显示 9 积分文生报价，确认后由生成护栏拒绝。 [旧报价](https://raw.githubusercontent.com/ganjmeng/ComfyArt/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/cases/omitted-reference/03-quote.png) | 提示只引用已选服装作为内容参考。费用卡、询价、图像提交、上传均为零。原服装仍在画布。 [新提示](cases/omitted-reference/05-refused-before-price.png) · [记录](cases/omitted-reference/requests.json) |
| 已上传服装，模型传入另一张真实存在的本机 PNG | 独立 aiohttp/MCP 对照中，错误 PNG 通过报价和编辑提交。 [旧独审日志](https://github.com/ganjmeng/ComfyArt/blob/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/independent/319-studio-runtime-catalog.log) | Chromium 的真实 Send 只带原服装。另一张 PNG 存在于本机媒体库，错误 URL 在报价前被拒。询价、图像提交和上传均为零。 [新提示](cases/different-reference/05-refused-before-price.png) · [记录](cases/different-reference/requests.json) |

正向流程保留了女模特、皇家蓝、亚洲人和暖米色背景侧身站姿两轮答项。两张卡初始零预选，真实浏览器收到两次 HTTP 200 的 `verify_approved_image_source` 回执，均为 `current:true`。一次 Start 后发出一个 Sunburst edit，`aspect_ratio=3:4`、`resolution=2k`，服装上传来自归档 PNG 原字节，SHA-256 `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165`。两次本机查询、一次上传和一次编辑提交。最终一张 1536×2048 替身成图和原图都在画布，任务自检确认只交付一张成图。 [首轮问询](cases/with-garment/01-question.png) · [第二轮问询](cases/with-garment/02-question.png) · [报价](cases/with-garment/03-quote.png) · [画布](cases/with-garment/04-canvas.png) · [请求与浏览器回执](cases/with-garment/requests.json)

历史 Lovart 实际消耗为 17 积分，产出原图为 1536×2048。此次 ComfyArt 使用的占位图用于核对来源、报价、提交和尺寸，实际棚拍画质与对外计费仍待验。 [历史画布](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/qa/result-page.png)
