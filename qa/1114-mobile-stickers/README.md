# #1114 手机直播三件套

同阶段对照为历史 Lovart 独立贴片 [顶](../../911/lovart-ai/live-promo-decor/result-04.png)、[侧](../../911/lovart-ai/live-promo-decor/result-06.png)、[底](../../911/lovart-ai/live-promo-decor/result-05.png)。[整版](full.png)与[高光试稿](gilt.png)只演示我方贴片在[既有实付底图](../1120-text-free-background-real-fe603918/supplier-original.png)上的效果。没有对应 Lovart 合成图。

三块透明画板共 26 层，试稿 42 层。两套均在 b12204bf 用共享 MCP 工具排版并调整编辑器圆角。sources.json、gilt-layout.json 是图层记录，每组含宽、高和图层列表。每层依次为 x、y、宽、高或字号、填色或 90° 等距渐变色列表、圆角或文本。文字居中，Noto Sans CJK SC 900。同文多层用于字影。布局记录不能直接作为工程导入。

整版 1152×2048。三张贴片作为独立 PNG 放在 (96,70,960,320)、(878,1060,202,404)、(312,1487,528,176)。三贴和整版首次、重启 Chromium 后、工具栏 1× 导出三份逐字节一致。measurements.txt 中 gaps 表示按画面等比缩放并取整，alpha ≥ 128 的可见区域与右侧 16 px、底部 20% 模拟控件之间的水平和垂直余量，未验证实际播放器或主播站位。脚本驱动，未验默认 Agent 自主生成。
