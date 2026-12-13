# #911 / #1226 · 云端分层 PSD 导出

选择性适配 [上游 8f533b82](https://github.com/jtydhr88/ComfyArt/commit/8f533b82b7efdacfd81d5a1a17bd6a1f7303d049)，保留云端导出及模型路径。主干 0f29470c，候选 f1cc6523。只对顶层、未裁切、未旋转或翻转、完全不透明的普通图片走直绘。其余经共享渲染器处理并固定图层边界。

在 Chromium 打开新项目，将[公开拼布对照图](https://github.com/ganjmeng/ComfyArt/blob/83001131bb566ffda9c0a1c86143c02c7f411c0c/qa/1215-fabric-native-local-cover/fabric-cover-native-comparison.jpg)用 place_image 分别取 (24,94)、(808,94) 起始的 373 方图，左右并排，多选下载 PSD。两版均为 2412×1206，多选两层。下面是实际下载合成图的等比缩览。

![操作](selection.png)
![旧版两层均写入完整原图](before.jpg)
![修订后两层分别对应选定区域](after.jpg)

ImageMagick 解码逐层拼合与合成图逐像素一致。旧版两个层的 RGBA 指纹相同，新版不同。将各层缩回 373 后与 MCP 的两张原尺寸预览比较，RGB 平均绝对差由 81.83、84.86 降至 5.33、5.76。插值有差异。未改变现有输出密度或源素材，图片中剪刀原本已出画。

另以偏心蓝色块冷开验证裁切及翻转。临时浏览器探针覆盖上下翻转、父画板顺时针 90° 和图层越界。画板外左半层 256 列均透明。measure.json 中色块坐标为各层局部闭区间。额外探针使用同一 dist，正式回归仅扩展原有放图用例。未覆盖所有 PSD 效果或 Photoshop 客户端。
