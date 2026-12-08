# #1109 · SONA 四件套原件与原生画板

冻结范围为桌面蓝牙音箱「声屿 SONA Mini 2」，答项 B/C/A。交付一张身份锚图与三张独立分区，文案中英混排，规格对照上一代 SONA Mini。两侧各建自己的产品锚点。两侧产品是同一简报的工业设计诠释，模型与渲染角度各有差异。 [冻结简报、原件和 Lovart 历史回执](https://github.com/ganjmeng/ComfyArt/blob/380fdd32feb8e945a96a52982bbeef8e58487f5c/qa/1109-sona-originals-and-replay/README.md)

| 已归档阶段 | 可核实范围与保留结果 |
| --- | --- |
| Lovart 项目 `2xqftdeiy3gg` | 66 积分。锚图 2048×1536，三分区 2048×1152。 |
| ComfyArt 初轮 | 原生分两卡确认。Flare 生成 2224×1664 锚图，随后以同一锚图 SHA 编辑三张 2560×1440 分区。US$0.09 与 US$0.3105，合计 US$0.4005。两位独审通过锚图、首屏、卖点。第一张规格板漏掉本代已知三字段，保留 HOLD 原件。 |
| ComfyArt 补轮 | 沿用上述唯一锚图，同 16:9，单次 Start、单次上传、单个 Flare Edit 真任务。US$0.1035，累计 US$0.504。补图通过历史双审，三张通过的早期原件原样保留。 |

历史锚图至补图的角色、任务 ID、物理像素及 SHA 固定在合同。两侧八张正式范围内原件以及额外的规格 HOLD 原件均通过本地字节核查。 [初轮实付与历史审图](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/README.md) · [规格补轮和双审](https://github.com/ganjmeng/ComfyArt/blob/0fd598bbed2b1314fcf0f3ff85038e548f7cf94c/qa/1109-sona-specification-repair-b53bd57/README.md) · [本轮冻结合同](CONTRACT.json)

## 同幅审图

| 项目 | 复核 |
| --- | --- |
| 锚图和产品身份 | 两侧均可见银灰圆柱、单个顶旋钮、环绕孔网和下部标识。Lovart 使用更宽扁滚花旋钮、明显上下金属环和较浅的台面；ComfyArt 的旋钮更细、深网罩更高，窄底圈刻有 SONA。这三点在右侧各分区同时复现。 |
| 首页首屏 | Lovart 的石材底座、页眉导航和 CTA 让首屏具备完整网站氛围。ComfyArt 的「声屿 SONA Mini 2」和英文短句使产品焦点直接，页面略偏静态横幅。此次签收为视觉板，导航与 CTA 仍是拉开表现的项。 |
| 核心卖点 | 冷灰基调统一。右侧通过金属叠片、同心声波、电池符号呈现铝镁合金、360°、24 小时，三对中英标题可辨。左侧的剖面和线稿更接近产品技术图，正文更多。 |
| 规格对比 | 右侧补图填写本代铝镁合金、360° 全向、24 小时，前代未知三格仍为横线。左侧有两台产品同框和概念示例额外指标，左侧比较氛围更强。右侧标题「产品 / Feature」语义轻微错位，390px 等比缩放时脚注偏小。既有语义化规格预览提供更清楚的移动端阅读。 |

![四件套左右原件与规格补图](../1109-sona-specification-repair-b53bd57/review/sona-originals-comparison.jpg)

## 原生独立画板与重开

在已有 SONA 同步树 `94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b` 上，Chromium 使用画布原生文件选择器逐一导入四张已付 PNG，再经公共 MCP 的 `create_frame`、`update_shapes`、`add_shape`、`add_text` 排列。共四个顶层画板、四个源 PNG 图层、四个浅灰几何铭牌和八个原生可编辑标题及说明。PNG 内部像素及其中的生成文字保持原样，编辑发生在周边原生图层。

实测移动首屏画板并调整一段说明，其他三张画板的几何和内容保持原值。完成原生自动保存后重开，位置与改文保存，四张画布图片重新下载仍与各自供应商 PNG 同 SHA。随后恢复原始位置与说明，保存本地项目快照。两项回归通过，供应商询价、任务、外部请求和新增费用均为零。此回放固定在既有同步树，当前 Draft 的正式 Gate 与角色签收沿用原台账。 [最新测试](native-09/browser.xml) · [机器回执](native-09/receipt.json)

首版暗色画布上的深色说明可读性不足。现版四个铭牌在同一暗色主题下用浅灰 `#E8EDF1` 底，标题为 `#172333`，正文为 `#465468`，计算对比分别为 13.45:1 和 6.53:1。铭牌与相邻原图之间保留 8 画布像素，原画板坐标及图片几何沿用首版。 [首版暗色低对比反例](native-06/native-four-artboards.jpg)

![首版与现版暗色铭牌对照，摘自两次原生截图](native-09/dark-caption-comparison.jpg)

![当前原生四件套暗色画布](native-09/native-four-artboards.jpg)

## 复跑

使用已构建前端的精确同步树、仓库测试依赖、Chromium 及三组历史档案路径。原件留在原档案，快照里的四个相对媒体地址由运行器重新导入。

```bash
evidence=/path/to/review-assets
suite=/path/to/sona-evidence
SONA_EXTRA_PYTHONPATH=/path/to/optional/test-dependencies \
  bash "$suite/run.sh" /path/to/pinned/ComfyArt "$suite/fresh-run" \
  "$evidence/911/product-website/lovart/originals" \
  "$evidence/qa/1109-sona-native-b53bd57/paid" \
  "$evidence/qa/1109-sona-specification-repair-b53bd57/paid" \
  94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b
```
