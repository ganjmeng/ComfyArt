# #1089 / #1090 历史实图双原件回放

固定候选 `d98f10c0e048f7ee17833ebfdccff72ab182a441`。真实 Chromium 经技能广场、Composer、MCP 与本机 WaveSpeed 替身完成 A/A、两次原生确认及落位。锚点和首图为已付费历史原件。本轮外部供应商请求为 0，新增费用 US$0.00。

![锚点 JPEG 和主图 PNG 在 Chromium 画布中的完整落位](06-canvas.png)

两轮都用完全相同的雾栖云朵灯简报，最终交付范围为一张 1:1 首图，两张原件均为 2048×2048。历史实付 A/A/A 面向 20–30 岁年轻租房女性，并单选奶油白与浅木色；本次冻结 A/A 面向 25–35 岁独居都市青年，问卡只有范围和受众。历史锚点路由是 Seedream 5.0 Pro，本次流程通过 Flare 路由接收同一历史原件。主图路由均为 GPT Image 2 Edit。图片显示历史视觉成果，本次脚本规划和路由回放验证应用流程。 [历史原件与运行档案](https://github.com/ganjmeng/ComfyArt/tree/3146bbd1ad3872f76df2060a342de2f310c96549/qa/pr1090-dbc4f731) · [Lovart 冻结基准](https://github.com/ganjmeng/ComfyArt/tree/4e5782bc9edb56b0c69320dbe189d224a0434a9f/911/taobao-product/lovart)

- 第一张单行报价为模拟 9 积分；实际等待锚点落板后才出现第二张单行报价，模拟 11 积分。两次 Start 均返回 HTTP 202，各产生一次本地提交。 [A/A 问卡](01-question.png) · [锚点报价](02-anchor-quote.png) · [首图报价](03-dependent-quote.png) · [首图确认前只有锚点](04-one-placed.png)
- 首图报价和提交使用 `wait_generation` 返回的同一锚点 shape，模式为 `content`。唯一的 multipart 上传与锚点原件 SHA-256 一致。两张画布原图下载字节各自与历史原件一致，截图抽样的最大 RGB 通道偏差为 5。 [机器回执](receipt.json)
- 本地账本与 Usage 的两笔正金额均为 US$0.082 和 US$0.107，合计 US$0.189，属于本次替身报价。历史独立核账为 US$0.081 和 US$0.1045，合计 US$0.1855。 [历史核账](https://github.com/ganjmeng/ComfyArt/pull/1090#issuecomment-7400912713) · [JUnit](browser.xml)

本机复跑入口为 `/workspace/scratch/comfyart-1089-two-archive-replay/run-browser.sh`，接收独立输出目录。复制到其他位置时，脚本使用同级的 `left/manifest.json` 以及 `right/chat-text.txt`、`right/ws_c96deea05f3d_0.jpeg` 和 `right/ws_02914ee745d1_0.png`。`TAOBAO_CHECKOUT` 和 `LOOPBACK_GATE` 可指定符合固定提交的工作树与本机网络隔离库。 [冻结源文件目录](https://github.com/ganjmeng/ComfyArt/tree/4e5782bc9edb56b0c69320dbe189d224a0434a9f/911/taobao-product/lovart) · [历史实图目录](https://github.com/ganjmeng/ComfyArt/tree/3146bbd1ad3872f76df2060a342de2f310c96549/qa/pr1090-dbc4f731)
