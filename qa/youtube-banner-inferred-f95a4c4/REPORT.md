# Loomi Studio 原始 PNG 与方向板推断 · #1105 / #1110

在隔离复验提交 `f95a4c4fd4bf75ae34876e9dd658960480eb293c` 上通过两条真实 Chromium 回放。其正式候选父提交为 `5c3fc92782b29c0dce8173bef74e7d6b89ce402c`，隔离差异是 #1181 通用 PNG 识别修复及测试。148 个 `dist` 文件按 Git blob 比对通过。两条均用原 Lovart brief、原始 PNG 和本机模型、图像 API 替身，真实费用为零。 [精确源码与产物](checkout-provenance.json) · [逐例结果](cases.tsv) · [复现](replay/README.md)

| 第一阶段模型参数 | 实际供应商请求和用户操作 | Chromium 证据 |
| --- | --- | --- |
| 报价和生成均显式传 `banner_stage: "board"` | 两次询价，两次 Start，先提交一次 16:9 2K 方向板，选 A 和精确排版后只提交一次 16:9 2K 无字底图。 | 16.77 秒通过。 [方向卡](original-png/02-ask-first.png) · [画布](original-png/05-final-canvas.png) · [请求回执](original-png/requests.json) |
| 报价和生成均省略 `banner_stage` 字段 | 从第一张卡接受的选项推断方向板，实际第一条请求写入方向板的三层结构。随后同样只提交一张引用方向板的无字底图。 | 17.48 秒通过。 [方向卡](implicit-board/02-ask-first.png) · [画布](implicit-board/05-final-canvas.png) · [请求回执](implicit-board/requests.json) |

两条回放的问询初始均未预选，选项依次为 A/A/A、A/A。模型发出的方向问题没有缩略图地址，服务器据已落图的同一个原始方向板填充三个预览。三个 DOM 图像都完成解码，原图尺寸均为 2048×1152，图像请求返回 HTTP 200。等待方向确认时，本机统计为一次询价、一次提交、零上传。两条回放的第二阶段报价和生成都显式使用同一已落图 shape 的 `content` 引用，上传字节匹配归档 PNG。选择板和无字底图从浏览器下载后均与归档逐字节一致。 [Lovart 原件、问题与答项](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner)

本地 `compose_banner_text` 每次都输出 2560×1440 的同一终稿。三行墨迹均在 strict core `[642,551,1918,889]` 内，下载 PNG 与放大的无字底图相比，共改变 24,236 个像素，边界 `[820,615,1347,818]`。合成没有供应商调用。终稿 SHA-256 `f9b57981f4a37c6e2e5f5649c4cf54afb9d96d52898ec1d9d6db66ea57df8615`，与既有下载逐字节相同。 [终稿下载](https://raw.githubusercontent.com/ganjmeng/ComfyArt/46e346b24500195fa87443768c62155b0fc8c037/qa/youtube-banner-833169d/lossless-rgb/06-final.png) · [上一候选原始 PNG 证据](https://github.com/ganjmeng/ComfyArt/blob/307b51d6799fb6fa9d679da7c959b004969b7783/qa/youtube-banner-strict-44bbdade/REPORT.md)
