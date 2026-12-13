# #1214 迪化街展陈 · 45b5730f 原生回放

2026-12-13 UTC 在隔离的本机浏览器中，使用 [外部 ZIP](dihua-layout-study.zip) 与 #1214 冻结简报及同一张原始 JPEG，完成导入、普通 Reference 上传、画板创建、双方案审图、全新 Chromium 进程重开和原生 1× 导出。ZIP 只含 [SKILL.md](SKILL.md) 和 [layout.json](layout.json)，两项逐字节核对通过。安装后从应用读回的版式与压缩包一致。

[交付 PNG，1536 × 2048](release/inset.png) · [冷开截图](release/reopened-poster.png) · [审图选项](release/review-options.png) · [全幅预览](release/whole-poster-review.png) · [蓝牌 1×](release/blue-sign-1x.png) · [384 宽预览](release/poster-384.png)

画布保留独立参考照。主照片与局部使用同一资产，四组繁体文字仍可编辑，主标题 228 px、字重 700。主照片与历史原生稿的对应区域像素完全一致。在 384 px 海报宽度下，蓝牌在主图和局部的显示宽度分别约为 14.39 和 65 px，原照片中的模糊细节保持原状。选案和冷开交付的下载地址、内容版本、SHA-256、实际文件均相同。[交付回执](release/receipt.json) · [几何核对](release/geometry.json) · [测试结果](release/test.junit.xml)

本回放使用本地固定规划器与模拟选案。对照稿仅用于审图，交付一张带局部的海报。供应商提交和新增费用均为零。Lovart 同简报成片及人工审美签收仍待补齐。首次诊断发现旧回放在对话前创建画板，导致应用自检要求追加步骤。正式回放在原始简报对应的对话中通过 MCP 创建交付画板，冷开检查增加了错误提示断言。

测试源码来自 3b3a9501 的 Git 归档，应用唯一改动为 45b5730f 的 reviewed_html.py 文案补丁。锁定该文件 Git 对象和原版 dist 树，详见 [版本指纹](release/pins.txt)。本工作区可运行 `python -B verify.py` 离线复核，或 `bash run.sh new-replay` 在新目录重跑。浏览器回放依赖工作区夹具、Chromium、Noto CJK 字体及本地回环网络。
