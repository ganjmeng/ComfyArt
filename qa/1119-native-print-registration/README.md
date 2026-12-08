# #39 换装印花局部重排

同一冻结人物照片、960×970 服装参考、Lovart 实付原图和 ComfyArt 实付原件。ComfyArt 的 1664×2224 供应商 PNG 按已验稿等比放置在 1536×2048 原生画框。独立贴片取真实服装参考及实付照片的印花局部，沿手工标记的两条项链路径挖空。贴片可独立移走，付费原件和两张参考的 SHA 不变。

![Lovart 原图、ComfyArt 实付适配、源印花可编辑试排近景](comparison.jpg)

| 同一 1536×2048 近景窗口 | 亮色印墨跨度 |
| --- | --- |
| Lovart 原件 | 223×135 px |
| ComfyArt 实付原件的尺寸适配 | 198×108 px |
| 单层可编辑试排 | 218×128 px |

同一阈值下，宽度差由 25 px 降到 5 px，高度差由 27 px 降到 7 px。四个阈值全部更接近对照。亮色跨度仅衡量印墨覆盖。一轮只用服装参考，尺寸接近但细节更糊。当前独立贴片保留较清晰的实付图案细节，项链两侧仍见纹理断点，整体印花清晰度与 Lovart 有差距。印花保真维持 HOLD。1536×2048 的原生导出通过，历史实付图尺寸仍保持原记录。

贴片只改变其 alpha 内 30,954 个像素，alpha 外及两条项链保护带内均为零差。两次隔离 Chromium 回放及重开后导出同 SHA `5756f3db…`。零生成报价、零任务、零新增费用。

![重开 ComfyArt 原生画布](reopened-portrait.jpg)

- [近景量化](print-comparison.json) · [两次回放](portrait-receipt.json) · [复跑回执](repeat.receipt.json) · [全图 PNG](exact-portrait.png) · [独立 RGBA 贴片](original-garment-print-layer.png) · [只用参考的反例](garment-only-counterexample.jpg)
- [历史两侧真图与有序参考](https://github.com/ganjmeng/ComfyArt/blob/04e9e6832f2c2d4a3e1f461443aa9dfb1bfdca21/qa/1119-clothing-real-ordered-d3400216/README.md)

使用干净的精确 `cab4557f` checkout，保留原提交 dist。复跑在无密钥、仅回环环境完成。

```bash
fixture/run.sh COMFYART_CHECKOUT NEW_OUT LOVART_CLOTHING_DIR FIRST_PAID_DIR cab4557fec223042f625e2ec28fa5f4b2fe2d815
python fixture/measure.py NEW_OUT LOVART_CLOTHING_DIR/result-original.png
```
