# Studio Model 棚拍问询、服装引用和尺寸 · #1101 / #1107

在真实 Chromium 回放 `31975d0156a5402ea141923f78f0ce467be766be` 的已提交前端，148 个 `dist` 文件逐个对应 Git blob。输入沿用 Lovart 归档中的服装 PNG 和「用这件衣服做电商详情页的棚拍上身图，3:4竖版。不要加任何文字。」模型和供应商端点使用本机替身，真实供应商调用和费用均为零。 [固定输入与答项](replay/frozen-brief.json) · [构建指纹](checkout-provenance.json) · [复现](replay/README.md)

| Lovart 历史真实记录 | ComfyArt 本机 Chromium 回放 |
| --- | --- |
| 上传服装后，先选女模特、皇家蓝高饱和纯色和亚洲人，再选暖米色色纸背景与侧身站姿，两轮余额均为 1985 积分。 [首轮选项](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/qa/question-card-top-selected.png) · [第二轮与完整的首轮答项](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/qa/question-followup-selected.png) | 广场直入输入框。两张问询卡初始均未预选且可自填，真实浏览器依次提交 A/A/A 与 A，两次 HTTP 202。供应商统计在问询期间为零。 [广场](cases/with-garment/00-plaza-composer.png) · [首轮](cases/with-garment/01-question.png) · [第二轮](cases/with-garment/02-question.png) |
| GPT Image 2.6 Sunburst 实际生成一张 1536×2048 原图，余额从 1985 到 1968，实际消耗 17 个 Lovart 积分。 [历史画布与费用](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/qa/result-page.png) · [原始成图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/result-original.png) | 本机报价显示 11 积分，确认一次后仅发出一次 Sunburst edit POST，`aspect_ratio=3:4`、`resolution=2k`，精确引用原 PNG。已上传服装和一张 1536×2048 棚拍占位图同在画布。 [报价](cases/with-garment/03-quote.png) · [画布](cases/with-garment/04-canvas.png) · [请求及画布回执](cases/with-garment/requests.json) |

正常回放的服装上传保持 PNG 原始字节，960×970、217,318 字节，SHA-256 `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165`。收到真实 `wait_generation` 画布回执后，完成检查为 1 张，浏览器以纯文本收尾。替身图仅用于核对布局、尺寸和提交链路。方向光、服装色彩、廓形与印花、文字和真实费用仍需实际验收。 [原始服装](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/input/garment-input.png)

| 缺陷对照 | 本机供应商询价 / 提交 / 上传 | 实证 |
| --- | ---: | --- |
| 无服装上传，模型直接提案 | 1 / 1 / 0 | 显示 9 积分报价。一次本机确认发出没有 `images` 的 Sunburst 文生图 POST 并以 `done` 结束。 [报价](cases/missing-garment/03-quote.png) · [画布](cases/missing-garment/04-canvas.png) · [请求](cases/missing-garment/requests.json) |
| 两轮问询已完成，但模型漏传真实上传的服装引用 | 1 / 0 / 0 | 同样显示 9 积分文生报价。点击确认后，已有生成护栏要求补服装 shape id，实际没有提交。 [报价](cases/omitted-reference/03-quote.png) · [拦截后画布](cases/omitted-reference/04-canvas.png) · [请求与拒绝原因](cases/omitted-reference/requests.json) |
| 独审提供另一个合法本机 PNG | 记录一次询价、一次本机 edit POST 和一次上传 | 独审脚本经真实 aiohttp 和 MCP 路由复现。不同图片通过报价与提交，最终编辑请求使用了替换参考。该独审没有使用 Chromium。 [独审日志](independent/319-studio-runtime-catalog.log) · [独审重放](independent/test_319_studio_runtime_control_catalog.py) |

三条浏览器回放为一条正常通过和两条缺陷复现。反例的验收期望是报价前拦截，因此其 pytest 结果按预期报红。 [逐例结果](cases.tsv)
