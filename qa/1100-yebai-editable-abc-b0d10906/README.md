# #25 野白电台三案方向板与可编辑色板

简报围绕城市微徒步与轻量户外装备测评，未上传标识、头像或参考。第一轮 B/A/A 锁定中主英辅、固定虚拟人物、约 30 岁男性城市机能户外。第二轮 A+B+C/B/A 选三类内容、头像/横幅/封面以及「城市微徒步 · 下班后的三公里」。Lovart 花费 45 积分生成三张 2048×1152 真板，到方向卡后停手。ComfyArt 第二轮用相同答项和无来源条件，通过共享图像工具显式指定 Flare 2K / 16:9。三张 2560×1440 实付原件各 US$0.09。两轮六张累计 US$0.54。 [冻结简报](https://github.com/ganjmeng/ComfyArt/issues/1099) · [Lovart 的原件、角色与停点](../1100-creator-identity-originals/README.md) · [ComfyArt 第二轮实付原件](../1100-yebai-grounded-b0d10906/README.md)

![同一冻结简报的 Lovart 真板与 ComfyArt 重开后的可编辑方向板](lovart-yebai-editable-preview.jpg)

| 方向 | 同案视觉观察 | 本轮可编辑交付 |
| --- | --- | --- |
| A 路线档案 | 两边都有日光城市人像、线路地图、平台样片和五色。Lovart 的大景更接近城市纪实，ComfyArt 的近景与灰肩带在后续两案仍可辨。 | A 主板逐像素保留，在相邻同宽色板增加五个编辑色块和六个文字对象。 |
| B 暗房田野 | 夜蓝、暖灯和电影胶片边框成立。修正版仍可辨相同发型、脸型和橄榄夹克。独立色条是其原板的缺项。 | 补五色和六个文字对象至安全页脚，变化限于像素框 369,1376–2204,1412。 |
| C 田野笔记白 | 留白、装备小样与海军蓝字标成立。Lovart 更接近编辑手册的网格，ComfyArt 的蓝天照片更满，原件仅有两个小色点。 | 补五色和六个文字对象至安全页脚，变化限于像素框 369,1376–2240,1412。 |

三个右版的中英字标和指定封面文案可辨。同一虚拟人物的连续性有近景和斜侧脸支持，夜景改变了光色和主视角。五色均取自该案原图的 5×5 RGB 中位数。A 的相邻色板保留原板中的城市线稿和样片。B/C 延用已审取样与页脚空间。桌面画布可编辑，页脚色值在原尺寸和同源页脚裁切中可读。在整板缩览里，B/C 的色块与色值小于 Lovart 的原板色样，C 的照片和装备排布偏密。未把小字的移动端整板可读性计为通过。 [既有 B/C 独立可编辑证据](../1100-yebai-editable-palettes-b0d10906/README.md) · [已有公开 MCP 和方向卡接续](../1100-yebai-public-palette-delivery-b0d10906/README.md)

![A 案从原画取样的独立可编辑色板](a-palette-native.png)

![B/C 重开后原生页脚的同范围裁切](b-c-native-footer-detail.jpg)

近景仅裁切两张实际 1× 画布合成的页脚，原始像素框为 x 348–2268、y 1365–1426，然后等比缩小。

## 原生复验与证据边界

在 b0d10906119358a977a044d1f130b6bfb05d8dcc 的默认工具链上，受控 planner 实际完成三张方向原图的放置及四个原生画板。15 个取样色块和 18 个文字对象可编辑。三块色板的标题实际改写、保存并恢复。另页重开后，三个 2560×1440 导出与 A 的 2560×136 相邻色板均与重开前逐字节一致。三份 PNG 原件的应用回读 SHA 与供应商原件一致。原工作页的保护方向卡绑定这三个原件，始终零预选、提交禁用。新开的页面恢复画板，未自动恢复正在等待中的方向卡。此轮未点击 Continue 或选方向。一次模拟 Start，三个历史原件回环响应，第二阶段报价及外部供应商请求和费用均为零。 [方向卡截图](direction-stays-unselected.png) · [结构化回执](receipt.json) · [Chromium 回执](chromium.xml)

第一轮实付反例继续保留。原版本多处人物特征和文案偏离；第二轮原始 B/C 的色板缺项仍按原记录标 HOLD。本轮组合为回放同一实付原件之后的原生衍生画板。历史原件、失败例和真实账务使用各自的归档。此处仅存小预览、回放夹具和结构化回执。 [首轮付费反例](../1100-yebai-paid-b0d10906/README.md) · [第二轮原件索引和 SHA](../1100-yebai-grounded-b0d10906/reference/direction-originals.json)

正式 Draft #1100 当前 331059cb。本次回放 tree 6ed6747749979bc55aad8dd145c932d0a3d63340、dist 6ff1e99614677786a2638de4f9c19b5ac4ffb541。默认规划自动生成色板、正式候选签收和选方向后的头像、横幅、封面另有验收范围。 [Draft #1100](https://github.com/ganjmeng/ComfyArt/pull/1100)

## 重跑

复用 [B/C 原生色板证据的同一回放依赖](../1100-yebai-public-palette-delivery-b0d10906/README.md)。两个原图路径指向已归档原件。脚本始终使用 archived 模式，清空进程环境并锁定回环。

```bash
YEBAI_LEFT_ORIGINALS=/path/to/lovart/originals \
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash fixture/run.sh /path/to/creator-replay /path/to/pinned/ComfyArt \
  /path/to/corrected-paid-originals fixture/layout.json /tmp/yebai-editable-abc
```
