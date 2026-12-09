# KIGU 小尺寸标志试验

基线为 #22 已留档的可编辑 SVG，SHA-256 `9c801b04…`。该矢量来自同案 Qwen 实付图的离线描摹清理。Lovart 栏为历史真 PNG `544e0493…` 的 Chromium 等比显示。本轮只优化局部手工矢量，历史实付原件与画布保留。

![32px 和 64px 同倍率像素对照](run-01/scanline-comparison.png)

适配版保留窗框、桌沿、桌脚、空笔筒和白底。SVG 只有两条窗框 path 修改。32px 两根直窗线位于 x=9、11，中间 x=10 为纯白。左上斜线也有独立白口，桌角和笔筒的像素没有变化。图形仍无文字。

| 32px 固定扫线 | 基线亮度 | 适配亮度 |
| --- | --- | --- |
| 窗框 y=7、x=8…12 | 255, 133, 166, 166, 255 | 255, 20, 255, 20, 255 |
| 斜线错位 x=6、y=11…13 | 105, 165, 145 | 82, 255, 92 |

64px 窗框在同一相对位置为两列深色、两列纯白、两列深色。斜线白口在不同相位仍有抗锯齿，32px 笔筒的空口沿仍软。Lovart 是不同的实心桌面和灰色窗面构成，固定相同坐标仅方便重放。本轮没有对历史原件增加签收条件。

PNG 由 Chromium 156 在 DPR 1 下实际截取图形像素。独立浏览器上下文从同一保存内容重开，六份 32/64 PNG 均逐字节一致。适配与基线像素差只落在窗框区域，32px 为 `[4,5,12,16)` 的 49 个像素，64px 为 `[8,11,24,31)` 的 151 个像素。两种尺寸在 y≥16（64px 为 y≥32）的桌体和 x≥22（64px 为 x≥44）的笔筒均无 RGB 差异。阈值与原始亮度数组见 `run-01/receipt.json`。

## 复跑

运行器使用现有 Chromium、Playwright、Pillow、C 编译器和项目公开回环夹具。所有页面保留在离线浏览器，原始 Lovart PNG 可选。输出目录应尚未存在。

```bash
bash run.sh ./loopback.c ./run-01/baseline-editable.svg /tmp/kigu-small   --lovart /path/to/lovart/turn1-01.png
```

`run-01/adapted-editable.svg` 保留矢量路径，可以继续调整。该衍生成品定位为小尺寸用图，默认生成和历史原件的正式签收另行跟踪。

## 原生项目重开

在现成 ComfyArt 精确版本 `cab4557f`，共享 `place_html` 把四份内联矢量保存为项目 HTML 画板。重开后，浏览器实际打开原生预览并获取基线、适配稿各两种物理尺寸的 PNG。四张图的重开前后 SHA-256 均相同，窗框白缝和斜线白口的关键扫线与独立渲染相同。内联 SVG 路径保留在画板 HTML 源和独立 SVG 中。画板界面以 HTML 对象存储这四幅矢量。

```bash
bash run-native.sh /path/to/clean/ComfyArt ./loopback.c \
  /tmp/kigu-small /tmp/kigu-native
```

环境未预装 pytest 时，可通过 `KIGU_QA_PYTHON` 与 `KIGU_QA_PYTHONPATH` 指向已有测试依赖。见 [原生预览](native-05/native-preview-reopened.png)、[回执](native-05/native-proof.json) 和 [Chromium 测试](native-05/browser.xml)。独立浏览器与画布 iframe 在少量抗锯齿像素上可相差，完整差异记录在回执中。
