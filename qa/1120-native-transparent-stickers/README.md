# Loomi 透明贴片与 9:16 合成审图

![Lovart 同阶段透明贴片，ComfyArt 原生贴片深底与浅底](alpha-stickers-stage-comparison.jpg)

三张原生独立 PNG 均含透明、半透明和不透明像素。顶贴、底贴各为 1920×640，侧贴为 1024×2048。组合画板有七处可编辑文字。浅底上的 Loomi 字标对比度偏低，侧贴小字在 390 px 缩览可读但比 Lovart 更小。两项纳入正式审图。

![Lovart 和 ComfyArt 同阶段实付无字背景](lovart-comfyart-real-background-stage.jpg)

![Lovart 历史母版、ComfyArt 实付无字背景与原生派生合成](lovart-paid-background-native-overlay.jpg)

ComfyArt 实付无字背景原件为 1536×2752，物理尺寸继续 HOLD。从同一原件对称裁切并等比导出 1152×2048，衣服像素和贴片之外的像素与同尺寸底板一致。重开后原生导出 1× PNG，SHA-256 为 `88c1ca2a4ee6bce5ef72c8eb9a283fd8ce790f5887c0e86f6370e93cb4065412`。手机缩览、独立贴片及原生画布已核对。复用共享候选 `cab4557f`，从独立项目包重跑，五个 PNG 全部逐字节匹配，Chromium 通过 1 项，供应商新扣费 US$0。正式整套签收待完成。

![390 px 手机缩览](native-390px-preview.jpg)

![重开后的 ComfyArt 原生项目画布](reopened-native-composite.png)

[阶段 Issue](https://github.com/ganjmeng/ComfyArt/issues/1114) · [实付及原生派生 PR](https://github.com/ganjmeng/ComfyArt/pull/1120)
