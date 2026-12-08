# #1120 Loomi 直播侧贴 · Mobile CTA clearance

在同一张已付无字底图上，复现既有右缘重排。此次只把「进直播间看」所在的侧贴向右上移，等比缩小 7.14%。冻结的商品、衣服印花、顶贴和底贴保持。保留既有的 16 px 右栏压力条件，并加上从画面高度 80% 开始的下方遮罩。遮罩仅用于测试图，真实抖音布局、保护区域及整套验收另验。 [#1120](https://github.com/ganjmeng/ComfyArt/pull/1120) · [#1114](https://github.com/ganjmeng/ComfyArt/issues/1114)

![320 px 同宽对照，黑灰遮罩模拟侧栏与下方界面](loomi-cta-corner-comparison.jpg)

| 视图 | CTA 被遮墨迹像素 | CTA 墨迹高度 | 新版 CTA 距下方遮罩 | 新版 CTA 距右栏 |
| --- | ---: | ---: | ---: | ---: |
| 320 px | 172→0 | 11→9 px | 23 px | 1 px |
| 390 px | 303→0 | 13→12 px | 27 px | 4 px |

侧贴 1:2，位置和大小由 `(842,1340,252,504)` 调至 `(884,1248,234,468)`，单位是 1152×2048 原生画板像素。对照用同一阈值在侧贴内标定的 CTA 框中统计浅色墨迹。320 px 下 CTA 变小，且距模拟右栏只有 1 px。下方的「七天无理由退换」继续使用原底贴与原槽位，仍落在测试遮罩中。

![真实 Chromium 重开后显示 1152×2048 的原生直播场景](reopened-native-scene.jpg)

同一构图在两个 Chromium 项目中回放。1152×2048 新导出、重开后的共享导出与界面 1× 下载都为 SHA-256 `118b05170b904ddcfc72895d3b05892df099b358fde035ff1fd3922d9f9ebfe7`。恢复旧位置及尺寸可回到既有 `94789447…` 原生导出。衣服与印花保护区、顶贴与底贴文字框、侧贴新旧槽位之外零像素变化。三张透明 PNG 与实付背景重开同原字节。此轮报价、任务和新增费用均为零。供应商背景原图 1536×2752 的严格尺寸 HOLD 继续保留。 [原生回执一](native-01/receipt.json) · [原生回执二](native-02/receipt.json)

**English review note.** Under the fixed right and lower overlay simulation, visible CTA ink is fully retained at 320 and 390 px. The tighter 320 px layout leaves a 1 px right gap and shrinks the CTA ink height to 9 px. Actual player layout and full asset approval remain pending.

## 固定输入与复跑

- 背景源为实付任务 `9bd7448e…` 的 1536×2752 PNG，SHA-256 `056c5e2e249019582376a204dd17ab486431a308daf64284417341229c30fbb2`。 [实付原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1120-text-free-background-real-fe603918/supplier-original.png) · [既有同阶段左右实付背景](https://github.com/ganjmeng/ComfyArt/blob/abf74c8af745ce896c04a3c17102b1352f918d00/qa/1120-text-free-background-real-fe603918/paired-originals.jpg)
- 三张已归档的透明 PNG 从既有右缘回放 `inputs` 直接读取。侧贴 `4fe4fe74…`，其他两个哈希和保护轮廓见回执。同阶段左侧视觉参考为历史 Lovart 独立侧贴，不用于新试排。 [三张原生透明输入](https://github.com/ganjmeng/ComfyArt/tree/c8d7bc6e8ff20db7e742b4c16f9f7750fa091ba5/qa/1120-loomi-mobile-edge/inputs) · [Lovart 原始侧贴](https://github.com/ganjmeng/ComfyArt/blob/b73420ddd4aa05595859414a20b0346153c9727c/911/lovart-ai/live-promo-decor/result-06.png)

使用 `cab4557f` 精确应用检出与前端 `bfb5aa1f`，以及系统 Chromium、编译器、Python 测试依赖和 Noto Sans CJK。回放进程只允许本机回环。可用 `LOOMI_QA_PYTHON` 和 `LOOMI_QA_PYTHONPATH` 选择已有依赖。完整 PNG 由夹具重建。

```bash
background=/records/qa/1120-text-free-background-real-fe603918/supplier-original.png
stickers=/records/qa/1120-loomi-mobile-edge/inputs
out=/tmp/loomi-corner-cta-replay
bash run.sh /path/to/cab4557f/ComfyArt "$background" "$stickers" "$out"
python3 -B compare_corner.py "$out" /tmp/loomi-cta-corner-comparison.jpg
```
