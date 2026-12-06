# Loomi Studio 横幅问询、方向板与精确排版 · #1105 / #1110

在 `833169d4fe11d559793d17ab13993961a3efc2dd` 的已打包应用上进行两条真实 Chromium 回放。148 个 `dist` 跟踪文件逐个匹配 Git blob。保持 Lovart 的同一份无图 Loomi brief、两轮实际答项和图像参考。模型与图像 API 使用本机替身，真实请求和费用均为零。 [源码与产物](checkout-provenance.json) · [固定数据与回放](replay/README.md)

| Lovart 历史真实结果 | ComfyArt 本机复验 |
| --- | --- |
| 两轮选 A/A/A 和 A/A。先出三个方向的选择板、保留三行文案、纯图形，随后选方向 A 大留白和精确排版。 [首轮](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner/card-1.png) · [第二轮](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner/card-2.png) | 两张问询卡均为零预选，原样选择 A/A/A 与 A/A。一次确认后先落一张 2048×1152 选择板，三方向都在板上。等待方向答复时，统计为一次询价、一次提交、零上传。 [首轮](lossless-rgb/01-ask-first.png) · [方向板和问询暂停](lossless-rgb/02-board-and-direction.png) · [精确排版选择](lossless-rgb/02-ask-text-mode.png) |
| 选择板和无字底图均为 2048×1152。历史余额 1945→1930→1915→1900，共 45 积分。到达 `Code ready` 和 Agent Plus 继续入口时尚未产出文字终稿。 [历史账务与答项](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner/notes.txt) · [历史画布](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner/result-page.png) | 两次批准 HTTP 202 后，分别发出单图 16:9 2K 文生图与编辑请求。本机报价为 9 和 11 积分。第二条请求以当前选择板为 `content`，一次上传的字节与本次回放落图逐字节一致。生产 `compose_banner_text` 免费把三行文案排上无字底图，终稿 2560×1440，纯文字收尾。 [第一个报价](lossless-rgb/01-quote.png) · [第二个报价](lossless-rgb/02-quote.png) · [最终画布](lossless-rgb/05-final-canvas.png) · [本机排版原图](lossless-rgb/06-final.png) |

原始 Lovart PNG 回放在第一张选择板的下载阶段停止。真实供应商替身已返回与归档完全相同的 `fe40c2ac…` 字节，当前应用把文件头 800 字节内、PNG `caBX` 辅助块里的 `<svg` 标记识别为 SVG，实际等待回执报错。此分支只发生一次报价和一次提交，无落图、无第二次收费确认。 [原字节失败截图](original-png/diagnostic.png) · [失败请求与回执](original-png/requests.json) · [通用 PNG 修复](https://github.com/ganjmeng/ComfyArt/pull/1181)

完整回放仅去除了两张 PNG 的辅助元数据，保留逐字节相同的解码 RGB。20.29 秒完成。排版终稿 SHA-256 `f9b57981f4a37c6e2e5f5649c4cf54afb9d96d52898ec1d9d6db66ea57df8615`。与无字底图等比例放大后的独立像素差共有 24,236 个改变点，边界 `[820,615,1347,818]`。三行分别为「Loomi Studio」「AI 绘画教程 · 创意工作流」「每周二 / 周五更新」，其墨迹与所有改变点都在 strict core `[642,551,1918,889]` 及硬安全区内。 [本机两次生成、引用和墨迹记录](lossless-rgb/requests.json)

第二轮方向选择卡的三张缩略图显示断图。实际 DOM 源字符串为同一个选择板路径，但末尾多了 JSON 引号，导致 `type=output"`。同一个板已正确在画布落图，并在第二条编辑请求中作为内容参考。这一截图保留了独立的预览问题。 [断图实证](lossless-rgb/02-ask-first.png)
