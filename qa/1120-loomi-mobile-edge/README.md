# Loomi 直播贴片 · 320 / 390 px 右缘压力回测

在同一张已付无字背景上，使用上轮的三张原生透明贴片原文件。原生画布仅移动侧贴与底贴，给「进直播间看」留出右缘空间。遮挡模拟只用于下方对照图。

![320 px 宽，原生旧版与原生重排，右侧深色条模拟 16 px 遮挡](loomi-320-edge-before-after.jpg)

![390 px 宽，原生旧版与原生重排，右侧深色条模拟 16 px 遮挡](loomi-390-edge-before-after.jpg)

| 等宽缩览 | 16 px 右缘内的被遮 CTA 墨迹像素 | CTA 墨迹高度 |
| --- | --- | --- |
| 320 px | 19 → 0 | 10 → 11 px |
| 390 px | 17 → 0 | 14 → 13 px |

在各自的 CTA 文案框内，用同一阈值统计浅色墨迹。表中高度变化来自重新落位后的栅格化。侧贴尺寸原样保留，因此此轮验收的是右缘遮挡，最小 320 px CTA 仍约 11 px。右缘 16 px 是 QA 压力遮罩，交付评审和真实抖音播放器界面待验。

- 1152×2048 画板的侧贴由 `(895,1007)` 移至 `(842,1340)`，保持 252×504。侧贴落在舞台右侧，与主体保持距离。底贴下移 40 px，保持原版大小与内容。顶部、宝蓝 T 恤和胸口印花保留，原保护矩形与移动槽位以外的像素变化均为 0。
- 原生旧版导出复现上轮 SHA-256 `8b9df56271835d3f3d88601b8fd719a82f81559207d049929e7b30b057e20de6`。两个独立浏览器回放各自重开并重新导出，四次重排结果的 SHA-256 均为 `94789447d107f8919245fc55c4d87a2359169bec8d54c83fae0c5bd6ab99e897`。
- 原始供应商背景为 1536×2752，物理尺寸处于 HOLD，整套设计签收待验。新增外部请求、供应商报价、任务与费用均为零。[正式 PR](https://github.com/ganjmeng/ComfyArt/pull/1120)

![重开的原生 Loomi 画板](reopened-native-scene.jpg)

[机器回执](receipt.json) · [双跑 SHA](repeat-sha.json) · [首跑 JUnit](native-chromium-03.xml) · [复跑 JUnit](native-chromium-04.xml)

## 原件与复验

ComfyArt 的实付无字背景来自冻结任务 `9bd7448efa534020bcecffa7ec04d334`，SHA-256 为 `056c5e2e249019582376a204dd17ab486431a308daf64284417341229c30fbb2`。本目录的三张贴片均是上轮原生派生的精确字节，底图按既有对称裁切进入精确 9:16 画板。Lovart 的真实侧贴作为同阶段视觉参照，这次压力比对使用同一 ComfyArt 场景的前后版。[实付背景原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1120-text-free-background-real-fe603918/supplier-original.png) · [Lovart 同阶段侧贴](https://github.com/ganjmeng/ComfyArt/blob/b73420ddd4aa05595859414a20b0346153c9727c/911/lovart-ai/live-promo-decor/result-06.png) · [既有可读性审图](https://github.com/ganjmeng/ComfyArt/tree/review-assets/qa/1120-loomi-sticker-readability)

[顶贴](inputs/top-native-sticker.png) · [侧贴](inputs/side-native-sticker.png) · [底贴](inputs/bottom-native-sticker.png)

使用干净共享工具构建 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`、本地 Chromium 与既有 QA Python 依赖。运行器隔离 HOME 与端口，只允许回环。结果目录包含可重新取得的原生 1× PNG。这份归档保留尺寸校核、可缩览证据及夹具。

```bash
LOOMI_QA_PYTHON=/workspace/.comfyart-test/bin/python \
LOOMI_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-original.png inputs /tmp/new-loomi-edge-run
```
