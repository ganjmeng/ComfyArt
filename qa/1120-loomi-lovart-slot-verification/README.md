# Loomi 原交付清单与同素材重组

已登录的 Lovart 项目在末轮列出六项。先前已确认的 1080×1920 总览是审核母版。末轮的独立交付为无字背景、顶贴、底贴和侧贴，另列出先前方向板与母版。此清单没有列出贴片完成后新生成的合成原件。 [在线清单抄录](lovart-terminal-table.json) · [浏览器末轮截图](lovart-terminal-crop.jpg) · [冻结 Lovart 原件](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/live-promo-decor)

![Lovart 确认母版、按末轮坐标重组、两种固定遮挡](lovart-archived-sticker-placement.jpg)

从已归档实际背景和三张透明原件出发，按 Lovart 同一末轮给出的三个 1080×1920 画布坐标重组。贴片按等比例缩放并在槽内居中。顶贴明确采用 contain，侧贴与底贴的等比居中为本次重组取值。由此可单独评估建议位置和交付原件在固定遮挡条件下的表现。

| 视图 | 侧贴 CTA 的亮芯高度 | CTA 被遮亮芯 | CTA 距右栏 | 底贴可见像素被遮 |
| --- | ---: | ---: | ---: | ---: |
| 320 px | 4 px | 0 | 24 px | 9143 / 9143 |
| 390 px | 6 px | 0 | 33 px | 13440 / 13440 |

遮挡是 16 px 模拟右栏和从底部 20% 开始的遮罩。CTA 用独立透明层固定文字 ROI，量取暖色亮芯。底贴以 Alpha ≥ 128 统计。字体数据与 ComfyArt 新方案可能使用不同颜色阈值，可作几何和现场审图参考。实际抖音播放器的安全区仍待验证。此轮供应商调用与新增费用均为零。 [原件 SHA-256、已放置坐标和量值](placement-receipt.json)

重跑需要 Pillow、NumPy 与系统 Noto Sans CJK。该命令校验所有投入原件的尺寸及 SHA-256。两次复跑比较图和结构化回执逐字节一致。

```bash
python3 -B replay_lovart_layout.py /path/to/live-promo-decor lovart-terminal-table.json /tmp/loomi-original-layout
```
