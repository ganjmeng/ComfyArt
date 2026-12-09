# #37 Alex Chen C 职位窄体试排

沿用已归档的统一左线试排 `827fd93a…`，只将原生职位层从 35 px DejaVu Sans 调为 39 px DejaVu Sans Condensed。Chromium 的字体使用报告核实 32 个字形全部由 `DejaVuSansCondensed` 渲染，保留所有原词。真实像素复核显示 320 px 职位墨高从 **8 增至 9 px**，仍低于 **10 px** 目标，也未达到较早双列稿 `ffc0ab18…` 的 10 px。**这一版留作 HOLD 回执，保留上一版作为当前对照。** [#1118](https://github.com/ganjmeng/ComfyArt/pull/1118)

| 320 px 最右裁切 | 390 px 最右裁切 |
| --- | --- |
| ![320 px 已有对齐稿和窄体试排](viewport-320-before-after.jpg) | ![390 px 已有对齐稿和窄体试排](viewport-390-before-after.jpg) |

390 px 职位墨高维持 11 px。需要相同抗锯齿阈值的差分后才易看出 320 px 的一像素提升。桌面统一左线和署名分组继续成立，职位在最小预览中仍显细小。新职位墨迹 y=108–139，有 31 个源像素高，原为 28，不能直接当作平台实际手机可读性。对比度 10.14:1，职位右界 x=1300，最紧的裁切仍留 32 个源像素。三处文字的整体墨迹左界保持 x=752–754。原始裁切及固定于视窗的保守矩形均通过 253／253。5,932 个差异像素全部位于新旧职位行墨迹框内，其它画布对象经过状态检查。 [第一次原生回执](native-01/receipt.json) · [第二次原生回执](native-02/receipt.json)

![在 Chromium 重开的原生试排画板与付费源方向板](reopened-direction-c-artboard.jpg)

两次本机 Chromium 各关闭重开并点击 1× 下载，得到相同 1584×396 PNG，SHA-256 `e298e650098be88982045cab3b6d6e1733b209a6cb5843242c5fac78e62a5c92`。两个回执和两张手机对照均逐字节一致。原始右方向未选，具体 LinkedIn 裁切、实际设备与上线仍待验，本轮无报价、生成、外部供应商请求或支出。

## 回放

干净检出 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`，tree `83f6015edc36081c3ca34f221c6553316a8434b0`，dist `bfb5aa1fd3ef4ba5900bf351c91148741928fe20`。需要现有 Chromium、测试依赖以及本机 DejaVu 字体。测试通过共享画布工具重建付费源上的可编辑层，经原生编辑器的通用文字属性仅改变职位层字体和字号。用相同浏览器导出、字体报告和像素量测作为判据。

已付原件 2048×1536，SHA-256 `f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73`。冻结上一稿 `827fd93a701de75ebb9b1f30c9e553b80eb62e3bef09482a9917e5fe201d354d`。 [右实付源图](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png)

```bash
archive=/workspace/scratch/comfyart-911-frozen-evidence
repo=/workspace/scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt
ALEX_PAID_ORIGINAL="$archive/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png" \
ALEX_LOVART_ARCHIVE="$archive/911/lovart-ai/linkedin-banner" \
  bash fixture/run.sh /tmp/alex-c-condensed-role-new "$repo"
sha256sum -c SHA256SUMS
```
