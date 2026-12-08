# 声屿 SONA Mini 2 · 原生预览首屏到规格

在 #1109 的已付首屏和规格证据上验证一段连续路径。用共享 `place_html` 把 HTML 放进 ComfyArt，由原生 Preview 打开沙箱 iframe。点击「查看规格」会跳到双语规格标题并把焦点交给标题。规格表是可选取的 HTML 文本。原型止于首屏和规格，发布、独立网站、完整三屏流程以及真机没有纳入此次回测。

![390 px 整体对照。左为已付规格原图等宽缩览，中为原生首屏，右为从首屏点击之后的原生规格表。](sona-390-before-after.jpg)

## 实际回测

| 原生预览尺寸 | 规格附注中文逐行墨迹 | 规格附注英文逐行墨迹 | CTA |
|---|---|---|---|
| 320 × 760 | 17 / 16 px | 14 / 18 / 14 px | 点击并聚焦规格标题 |
| 390 × 844 | 17 px | 14 / 18 px | 点击并聚焦规格标题 |
| 1280 × 800 | 17 px | 18 px | 点击并聚焦规格标题 |
| 390 × 844，项目重开 | 17 px | 14 / 18 px | 键盘 Enter 并聚焦规格标题 |

CTA 的触控高度为 46 CSS px。附注前景与背景的 WCAG 对比度为 10.47:1。三个当代规格为铝镁合金声学腔体、360° 全向声场、24 小时续航，前代三项均保留「—」。各缺省视口都无横向溢出，`omnidirectional` 未被断成两行。重开后，上传至本机项目的 Hero 文件 URL 和字节 SHA 一致。

已付规格 PNG 等宽缩至 320 / 390 px 的附注墨迹分别为 6 / 7 px。Pillow 用 Lanczos 缩放后，在附注的已知矩形内逐行计数暗像素。新预览从同宽 Chromium 截图的双语附注元素逐行统计亮墨迹。两者描述的是实际视觉像素，缩图的提取结果仅适用于这张归档 PNG。对照图是便于在 PR 内浏览的缩览，精确值来自各视口原始回测。

[浏览器回执](run-05/receipt.json) · [JUnit](run-05/browser.xml) · [320 截图](run-05/320-after-native-specs.png) · [390 点击前](run-05/390-after-native-hero.png) · [390 点击后](run-05/390-after-native-specs.png) · [1280 截图](run-05/1280-after-native-specs.jpg)

## 原件与环境

- ComfyArt 已付首屏原件为 2560 × 1440，SHA-256 为 `b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e`。本机项目上传原件，HTML 只裁视图 `[1328,96,2488,1256)`。回测实际渲染坐标距指定裁框各边小于 0.5 原像素。[首屏原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-hero.png)
- ComfyArt 已付规格修订原件为 2560 × 1440，SHA-256 为 `39285344e90a7dd0880c6e0578d3bac487fe57f66678f9846aaab604603187d5`，作为等宽缩放对照。HTML 规格复用既有双语规格及附注。[规格修订原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-specification-repair-b53bd57/paid/supplier-specifications.png)
- Lovart 参考的真首屏和规格板分别冻结于 `turn2-02.png` 与 `turn2-04.png`。它们用于同案设计参考。此回测独立验收 ComfyArt 的响应式连续交互。[首屏](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/911/product-website/lovart/originals/turn2-02.png) · [规格板](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/911/product-website/lovart/originals/turn2-04.png)
- 通过的共享工具 QA checkout 为 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`，树 `83f6015edc36081c3ca34f221c6553316a8434b0`，dist `bfb5aa1fd3ef4ba5900bf351c91148741928fe20`。使用本机 Chromium，零外部请求、零报价、零供应商提交与零新费用。

普通相对片段 `#spec-heading` 在原生 srcdoc 预览中未通过 hash、滚动、聚焦的联合断言。最终原型明确指向 `about:srcdoc#spec-heading`，在 iframe 内保持无脚本导航。若在独立网页中复用，需要使用普通页面片段并单独复测。

## 复验

传入精确构建的现有干净 checkout、右侧首屏 PNG、右侧规格修订 PNG，以及新的结果目录。脚本隔离临时 HOME 和端口，仅允许回环网络。

```bash
SONA_QA_PYTHON=/workspace/.comfyart-test/bin/python \
SONA_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-hero.png \
  /path/to/supplier-specifications.png /tmp/new-sona-cta-specs-run
```
