Closes #1201
Refs #1202, #911, #1091, #1092

### 栅格导出与 PDF

在导出弹窗选取 PNG、JPG 或 PDF 后，倍率决定栅格实际像素。默认 PNG 2× 下载为画板的两倍。右键复制和快捷 PNG 下载沿用各自的原生行为。主干和两个候选的右键文件逐字节一致。

同一 320×240 画板的 PDF 1× 在主干和 #1202 中声明 320×240，却嵌入 640×480 JPEG。Poppler 可打开文件，但实际画面错位。#1212 让 PDF 页面、内嵌图像声明和 JPEG 的尺寸一致，渲染后红蓝色块回到画板中的原位置。

| 主干和 #1202 的实际 PDF 渲染 | #1212 的实际 PDF 渲染 |
| --- | --- |
| ![主干的 1× PDF 渲染](https://raw.githubusercontent.com/ganjmeng/ComfyArt/{{REVIEW_ASSETS_SHA}}/qa/1201-raster-consolidation-ac1b75cc/native/main/pdf-render.png) | ![#1212 的 1× PDF 渲染](https://raw.githubusercontent.com/ganjmeng/ComfyArt/{{REVIEW_ASSETS_SHA}}/qa/1201-raster-consolidation-ac1b75cc/native/pr1212/pdf-render.png) |

![#1212 画板输出选中 PDF 1× 的原生界面](https://raw.githubusercontent.com/ganjmeng/ComfyArt/{{REVIEW_ASSETS_SHA}}/qa/1201-raster-consolidation-ac1b75cc/native/pr1212/pdf-options-1x.png)

复用 #1202 的普通与有样式画板 PNG/JPG 1×、2×、3× 实物。补测准确模拟 tldraw 默认栅格像素比 2，检查 PNG/JPG 实际尺寸、默认 PNG 2×下载，以及 PDF 1×、2×的图像字典与 JPEG 字节。相同测试在 #1202 精确头得到两项 PDF 失败及 10 项通过，本候选 15 项定向通过，含两个原生 Chromium。此次无供应商任务或费用。 [#1202 既有回放](https://github.com/ganjmeng/ComfyArt/blob/0312313e493b0f079410abca7a658babaa04f7c9/qa/1201-raster-scale-native-873c634/README.md) · [三头实物、摘要及复跑](https://github.com/ganjmeng/ComfyArt/blob/{{REVIEW_ASSETS_SHA}}/qa/1201-raster-consolidation-ac1b75cc/README.md)

测试补丁 `ac1b75cc` 快进 `5bd01750`，dist 树一致。先前官方门禁结论保留在 `5bd01750`，本头正式角色签收和官方门禁待齐。#1202 保留独立状态至 Product、EL 确认这组证据与汇合路径。 [#1212 既有官方门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47956718118)

