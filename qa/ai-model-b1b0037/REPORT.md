# AI Model 头肩底图同输入回放 · #1102 / #1104

Chromium 实测 `b1b0037cabe89286958577942dff4a9732f48c68` 的打包应用，148 个前端跟踪文件逐个匹配 Git blob。用户发送「帮我做一张电商详情页用的模特头肩底图，3:4竖版。不要编品牌名、价格和数字。」未附图片。模型和供应商均使用本机替身，真实调用和费用为零。 [精确源码与产物](checkout-provenance.json) · [回放脚本](replay/README.md) · [Lovart 原始 brief](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/ai-model/msg.txt)

| Lovart 历史真实记录 | ComfyArt 本机 Chromium |
| --- | --- |
| 一张问询卡，历史选了清冷东方女性、纯白和直接出一张 3:4 的 A/A/A。 [历史问询上半部分](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/ai-model/qa/qa-01-questions-top.png) · [历史完整答项](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/ai-model/qa/qa-01-submitted.png) | 从广场直接进入带技能芯片的输入框。单张滚动卡只补模特身份与气质、背景两题，初始零预选且两题都能自填。选 A/A 后 HTTP 202。用户原文给出张数和比例，脚本没有为此发第三题。问询时价格查询、图像提交和上传均为零。 [广场直入](00-plaza-composer.png) · [两题问询](01-questions.png) |
| 历史实际消耗 15 个 Lovart 积分，原图为单张 1536×2048。 [真实原图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/ai-model/result-original.png) | 15 积分的本机报价经一次 Start HTTP 202，最终画布落一张替身图并纯文本收尾。 [报价](02-quote.png) · [画布](03-canvas.png) |

真实 Chromium 发起的报价和提交分别验证。价格请求的 `model_id` 是 `openai/gpt-image-2.6-sunburst/text-to-image`，输入 `aspect_ratio=3:4`、`resolution=2k`。确认后同一模型仅接到一个 POST，包含相同的比例和层级，未发送图片、`size`、`width` 或 `height`。替身依该 POST 生成 PNG，浏览器下载文件和画布原图属性均为 1536×2048，画布显示约 1024×1365。测试最终状态 `done`，自检交付一张。 [脱敏请求和浏览器回执](requests.json) · [实际下载的替身 PNG](mock-output.png) · [测试记录](browser.log)

从浏览器读取的技能指令和回放问询、生成提示、收尾文字均无厂商名称。费用卡保留动态来源标识 `Auto · GPT Image 2.6 Sunburst（ai-model 技能固定模型）`，对应主干保留的模型路由。此次使用替身核对问询、请求层级与像素，实际人物画质、留白和对外费用仍待实测。
