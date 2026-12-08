# #36 Loomi · 左右同阶段审图

**三张独立贴片的字文一致，整套发布仍待签收。** 左取 Lovart 历史实付透明原件，右取当前 ComfyArt 原生使用的三张透明 PNG。右侧比较沿用同一张 `4fe4fe74…` 侧贴。上轮已将其放入当前 1152×2048 原生合成 `118b0517…`，本轮只读审图，没有生成、外部调用或费用。 [项目 #1114](https://github.com/ganjmeng/ComfyArt/issues/1114) · [Draft #1120](https://github.com/ganjmeng/ComfyArt/pull/1120)

![Lovart 历史实付透明贴片与 ComfyArt 当前原生透明贴片](loomi-stickers-direct.jpg)

| 同阶段贴片 | 两边逐字复核的内容 | 原生尺寸和透明 |
| --- | --- | --- |
| 顶贴 | `Loomi`、`双11直播大促`、`宝蓝印花T恤·直播专属价` | 左 2048×688，右 1920×640，均为 RGBA PNG |
| 侧贴 | `双11`、`到手价`、`进直播间看` | 均为 1024×2048 RGBA PNG |
| 底贴 | `七天无理由退换` | 左 2048×688，右 1920×640，均为 RGBA PNG |

双方侧贴无金额数字。“双11”是活动名称。Lovart 用亮红星爆、厚字与高亮金边突出活动和到手价，CTA 放在星形内第三层。ComfyArt 在较暗的红色圆形章上使用较纤细的字，将 CTA 放进独立金边牌，第三层从主体区分开。79 px 等宽槽位里，左方近白大字更厚、主次更分明，右方纤细且 CTA 标签更宽。以相同阈值只量取各自手工圈定的 CTA 亮芯，1× 高度左 138 px、右 159 px，79 px 缩览为左 7 px、右 12 px。该读数反映亮芯占位，字体重量和真实播放器可读性仍需视觉复核。 [坐标、阈值和逐文件哈希](receipt.json)

左侧贴有 1,154,204 个全透明像素，最高 Alpha 为 254；右侧贴有 1,482,314 个全透明像素和 609,578 个全不透明像素。左右都保留部分透明像素。左右顶贴、底贴分别约 2.98:1 和精确 3:1，独立输出均按原尺寸审阅。

![两对同阶段实付原件、左侧末页独立素材和右侧现有原生合成](loomi-product-stage-comparison.jpg)

两侧均使用冻结的宝蓝印花 T 恤原图 `fc5b929f…`。母版、无字背景和现有右侧原生合成均能辨认圆领、两袖和胸前的横向灰蓝印花，左侧眼睛和右侧行走剪影可查，原件中无人穿着。母版中左侧 CTA 在肩部高度，右侧明显更靠下，右边框触及成片边缘。左方环形红台与倾斜的 Loomi 标识品牌化更强；右方以宝蓝商品居中、直立衬线字标、金色光束和更多丝带构成舞台。无字背景双方都保留产品和舞台，右侧原件 1536×2752 的严格尺寸仍为 HOLD。 [冻结商品输入](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/live-promo-decor/product-input.png) · [右侧实付母版回执](https://github.com/ganjmeng/ComfyArt/tree/04c5ade686007be7552ab6e43ddbece8bd58d6a0/qa/1120-live-promo-real-master-085d18e2)

| 阶段 | 实际配对范围 |
| --- | --- |
| 首轮方向板 | 左有 `result-01.png`；现有右侧案卷从实付母版开始。 |
| 合成母版 | 左 `result-02.png` 1080×1920，右实付母版 1440×2560。 |
| 无字背景 | 左 `result-03.png` 1080×1920，右实付背景 1536×2752。 |
| 独立贴片 | 左 `result-04/06/05.png` 的实付原件，右三个已归档原生透明 PNG。 |
| 贴片完成后的合成 | 左末页有三张独立贴片和先前已确认母版的交付说明，档案无此后新合成原件；右侧保有当前原生重排。实际抖音播放器的最终呈现仍待验证。 |

## 原件与复算

原件各自保留在已冻结提交。本目录只保存缩览、分析代码和回执。需准备 Pillow、NumPy 和 Noto Sans CJK。试排右图可用已发布的 #1120 角落 CTA 浏览器夹具从同一背景和三张透明贴片重建，保存的原生 1× 输出应为 `118b05170b904ddcfc72895d3b05892df099b358fde035ff1fd3922d9f9ebfe7`。 [Lovart 归档原图和末页](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/live-promo-decor) · [右侧无字实付原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1120-text-free-background-real-fe603918/supplier-original.png) · [右侧透明贴片](https://github.com/ganjmeng/ComfyArt/tree/c8d7bc6e8ff20db7e742b4c16f9f7750fa091ba5/qa/1120-loomi-mobile-edge/inputs) · [右侧原生合成重放](https://github.com/ganjmeng/ComfyArt/tree/d749a40846c345b6153e08740bdc3378cbc35ceb/qa/1120-loomi-corner-cta-cab4557f)

```bash
python3 -B review_stage.py /records/911/lovart-ai/live-promo-decor \
  /records/qa/1120-loomi-mobile-edge/inputs \
  /records/qa/1120-live-promo-real-master-085d18e2/paid-master-original.png \
  /records/qa/1120-text-free-background-real-fe603918/supplier-original.png \
  /tmp/loomi-corner-cta-replay/loomi-mobile-reflow-1x.png /tmp/loomi-visual-stage
cmp receipt.json /tmp/loomi-visual-stage/receipt.json
```
