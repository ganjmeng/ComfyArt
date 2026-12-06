# Loomi Studio 原始 PNG 与方向卡完整复验 · #1105 / #1110

真实 Chromium 使用隔离验证提交 `44bbdade54ddacfd040abe200f0572c13d1317cc`。其第一父提交是待审 `9f75d7b62ce18291d59e8f37970eb7b2f24be647`，第二父提交是通用 PNG 检测修复 `5a30b9d27e6c0fb6801c488cac18cea9fee2bec5`。前端产物与第一父提交相同，148 个跟踪文件逐个匹配 Git blob。模型和供应商 API 均在本机，真实费用为零。一次严格回放 17.89 秒通过。 [精确源码与产物](checkout-provenance.json) · [测试记录](browser.xml) · [回放](replay/README.md)

| 检查 | 真实 Chromium 结果 |
| --- | --- |
| 两张零预选问询卡 | 从广场用同一 Loomi brief 进入，回复 A/A/A，然后选方向 A 和精确排版。第一张方向板后等待用户，询价／提交／上传为 `1 / 1 / 0`。 [首轮](01-ask-first.png) · [方向提问](02-ask-first.png) · [排版选择](02-ask-text-mode.png) |
| 原始选择板和两次批准 | 选择板和无字底图均使用原始 Lovart PNG，分别为 2,446,569 和 2,991,436 字节，实际浏览器下载逐字节匹配归档。两次 Start 均返回 HTTP 202。第二条 Sunburst 请求从当前方向板 shape 取 `content`，发送一次上传，上传 SHA-256 与归档选择板一致。文生图、编辑的供应商请求均为 16:9、2K。 [方向板报价](01-quote.png) · [无字底图报价](02-quote.png) · [原始字节及提交证据](requests.json) |
| 三张方向缩略图 | 三个真实 `img.decode()` 均通过，天然尺寸均为 2048×1152，路径与同一落图选择板完全相同。页面观察到板图片请求 HTTP 200，三个选项都显示完整方向板。 [缩略图截图](02-ask-first.png) |
| 2560×1440 三行排版 | 生产 `compose_banner_text` 免费排版。三行墨迹及独立计算的像素差均在 strict core `[642,551,1918,889]` 内。改变区域 `[820,615,1347,818]`，24,236 像素，排版回执显示文字区域清晰。 [完成画布](05-final-canvas.png) · [墨迹坐标和回执](requests.json) |

两张原件 SHA-256 分别为 `fe40c2ac372c4a83c48068350c51f04846544d1507ddacadb20d647fb5ea9c5f` 和 `5ac7d687b7dc9ce3f46eceb2c69644f9e2c08596aa935ad659ae8123955c9a3d`。终稿 SHA-256 `f9b57981f4a37c6e2e5f5649c4cf54afb9d96d52898ec1d9d6db66ea57df8615`，与已归档的 RGB 无损对照终稿逐字节相同。 [Lovart 选择板和底图原件](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner) · [2560×1440 排版终稿下载](https://raw.githubusercontent.com/ganjmeng/ComfyArt/46e346b24500195fa87443768c62155b0fc8c037/qa/youtube-banner-833169d/lossless-rgb/06-final.png)

旧候选在原始 PNG 下载时报错，采用解码 RGB 相同的 PNG 后，仍出现方向缩略图断图。本轮保留两张原件的元数据并完成全部步骤。Lovart 历史实付 45 积分，停在 Agent Plus 继续入口。此次复验衡量排版、图像来源和交互，ComfyArt 的供应商实际画质与费用仍待实测。 [旧候选原字节失败与断图](https://github.com/ganjmeng/ComfyArt/blob/46e346b24500195fa87443768c62155b0fc8c037/qa/youtube-banner-833169d/REPORT.md)
