# Studio Model 来源与比例联合验证 · #1101 / #1107

两条回放使用真实 Chromium、打包提交 `058ea75b9a257d9400c0ae01cb7bb0fae6d988fa` 和历史 Lovart 服装 PNG。148 个 `dist` 跟踪文件逐个匹配 Git blob。模型和图像 API 使用本机替身，真实供应商调用与费用均为零。 [精确源码和产物](checkout-provenance.json) · [复现和固定数据](replay/README.md) · [逐例结果](cases.tsv)

| 输入 | 模型提出的尺寸 | 两次替身询价与获批编辑请求 | 浏览器结果 |
| --- | --- | --- | --- |
| 中文 brief 未写比例 | 16:9 | 三处均为 `3:4`、`2k` | 1536×2048，8.22 秒。 [报价](cases/default-portrait/03-quote.png) · [画布](cases/default-portrait/04-canvas.png) · [请求和回执](cases/default-portrait/requests.json) |
| 英文 brief 以 `Use a full-frame aspect ratio of 16:9.` 结尾 | 3:4 | 三处均为 `16:9`、`2k` | 2048×1152，7.13 秒。 [报价](cases/requested-wide/03-quote.png) · [画布](cases/requested-wide/04-canvas.png) · [请求和回执](cases/requested-wide/requests.json) |

两条均在 ComfyArt 的中文界面点击两张零预选问询卡，沿用 A/A/A 和 A 的既有答项。询价、提交和媒体上传在问询期间均为零。每条回放确认报价一次，浏览器两次回传 `verify_approved_image_source` 结果 `current:true`，服务器均响应 HTTP 200。每条仅提交一次 Sunburst edit，并以一张落图完成。 [默认比例首轮](cases/default-portrait/01-question.png) · [默认比例第二轮](cases/default-portrait/02-question.png) · [横版首轮](cases/requested-wide/01-question.png) · [横版第二轮](cases/requested-wide/02-question.png)

每条编辑使用同一份 960×970 服装原件，217,318 字节，SHA-256 `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165`。画布里的棚拍图为按请求尺寸返回的占位图。历史问询及真实 Lovart 成图 1536×2048、实际 17 积分见既有对照。缺源、漏引、错图拒绝保留在来源门禁的四条 Chromium 证据中。 [Lovart 与 31975d 基线](https://github.com/ganjmeng/ComfyArt/blob/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/REPORT.md) · [c1da734 服装来源验证](https://github.com/ganjmeng/ComfyArt/blob/be8da9b48c24d256f0fdd71c782e545ff4fe9dfb/qa/studio-model-source-c1da734/REPORT.md)
