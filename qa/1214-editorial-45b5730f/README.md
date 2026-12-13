# #1214 立面之間 · 全幅展陈版

[1536 × 2048 原生 PNG](release/poster.png) · [外部 Skill ZIP](dihua-editorial.zip) · [冷重开画布](release/reopened-poster.png) · [全幅审图](release/whole-poster-review.png) · [两版选项](release/review-options.png)

![全幅展陈版，384 像素宽](release/poster-384.png)

[冻结简报](brief-zh.txt)与[原照](reference.jpg)沿用同一组输入。顶部留白约 147 px，四组繁体文字共用宋体和左侧对齐线。标题字号 246 px，标题与副标题间的可见留白约 42 px。底部放置一张 1536 × 1152 完整原照，保留三段立面和原招牌，移除了旧版单独放大的蓝牌。小字的可读性仍受原照分辨率限制。[图像核验](release/geometry.json) 中，`source_jpeg_sha256` 为上传的 2400 × 1800 原照摘要，`lovart_output_sha256` 为 Lovart 同简报 1536 × 2048 成片摘要，`main_photo_rgb_sha256` 为新版海报下方 1536 × 1152 主图的 RGB 像素摘要。这一版的设计参考了 Lovart 已有成片，审美签收仍由评审决定。

2026-12-13 UTC，ComfyArt 45b5730f 通过 Chromium 两次独立回放。每次均导入 ZIP，核对应用读回的 [Skill 指令](SKILL.md) 和 [layout.json](layout.json)，上传原始 JPEG 并在画布保留独立参考。固定本地规划器通过共享 MCP 创建交付画板。审图选择采用脚本，未调用真实模型，供应商提交和新增费用均为零。随后关闭浏览器并启动新 Chromium 进程，核对图层、选案理由、选中预览与交付回执及文件。两轮 PNG 逐字节相同。

- [首次回执](release/receipt.json)及 [JUnit](release/test.junit.xml)
- [复跑回执](repeat/receipt.json)及 [JUnit](repeat/test.junit.xml)
- [复跑项目中的 10 条原生记录](repeat/native-records.json)包含独立参考、其图像资产、一个交付画板和七个可编辑子层。对照画板单独保留在测试夹具内。此文件为记录摘录。
- 资产元数据将 JPEG 标成了 `image/png`。上传前、画布放置及冷开下载的 JPEG 字节摘要一致。交付 PNG 内的图像经过缩放，使用完整源图范围。原照由 lumoplank 拍摄，[CC0 授权与来源记录](https://github.com/ganjmeng/ComfyArt/tree/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/yingzao)。

下载本目录并安装 Pillow，用 Python 3.10 以上版本执行 `python verify.py` 验证 ZIP、原照、简报、图层及两份回执。浏览器复跑另需工作区夹具及回环网络。测试对 3b3a9501 源码归档应用了该版本至 45b5730f 的唯一差异，并校验了应用文件对象与构建树。改动仅在外部 Skill 和测试夹具。
