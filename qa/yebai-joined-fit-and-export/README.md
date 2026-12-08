# #25 野白实付画板触控定位与精确导出

此回放将 #1220 的「适应选中」合到 #1212 的 PNG、JPG 与 PDF 倍率修订。320 px 触控 Chromium 选 B「暗房田野」，390 px 选 C「田野笔记白」。两套方向板使用同案 WaveSpeed 实付原件及归档可编辑页脚。实际从图层面板进入，共享缩放菜单定位，PNG 通过选中画板工具栏下载，JPG 与 PDF 通过项目顶栏导出同一个选中项，弹窗均明确选择倍率 1x。测试期间选中 ID 持续为同一个画板。

| 视口 | 触控选中画板居中 | PDF 原生导出面板 | PDF 72 dpi 渲染预览 |
| --- | --- | --- | --- |
| 320 px，暗房田野 | ![320 px 原生画布触控定位](b-320-fitted-board.jpg) | ![暗房田野，PDF 和 1x 已选](b-320-pdf-options.jpg) | ![暗房田野实际 PDF 的渲染预览](b-320-pdf-render-preview.jpg) |
| 390 px，田野笔记白 | ![390 px 原生画布触控定位](c-390-fitted-board.jpg) | ![田野笔记白，PDF 和 1x 已选](c-390-pdf-options.jpg) | ![田野笔记白实际 PDF 的渲染预览](c-390-pdf-render-preview.jpg) |

| 下载检查 | B 320 px | C 390 px |
| --- | --- | --- |
| PNG 和 JPG 的实际像素 | 2560 × 1440 | 2560 × 1440 |
| PDF 页面 MediaBox | 2560 × 1440 pt | 2560 × 1440 pt |
| PDF 图像字典与内嵌 JPEG 实际像素 | 2560 × 1440 | 2560 × 1440 |
| Poppler 72 dpi 渲染 | 2560 × 1440 | 2560 × 1440 |

PNG 下载与本轮 1× 画板基准逐像素一致，与历史同案画板导出的 SHA-256 一致。PDF 内嵌的 JPEG 与独立 JPG 下载逐字节一致。实际布局通过同源 PNG 验证，像素差仅位于归档的可编辑页脚范围。触控操作前后从应用回读的实付原件逐字节一致。同一个本地项目副本中操作前后画板 PNG 与对象数据也一致。零实际方向选择、第二阶段报价、供应商调用及新增费用。 [回执和文件 SHA](receipt.json)

试验中两个触控视口各访问一套画板，完整覆盖定位、真实文件下载与 PDF 页面验证。测试对象是既有方向阶段画板，后继头像、横幅和封面另验。整板缩览页脚的小屏字号另有范围。

## 固定提交

- #1220 源码来自 `bacdfb86f78634d35a1defadcb943c8a8fb809f2`，`src/ui/Zoom.tsx` blob `396377b4b3413a4ccf0c8c486d117a48027a1304`。
- #1212 父提交 `ac1b75ccd049c37559d6a82a77e1c9b91540fd23`，`src/ui/ExportDialog.tsx` blob `8b318b093522e7d13e5463dc6d1c0a37b8957c26`。
- 本地合成 `167440ce54ba66316ad859764c113cbbe5fb431f`，tree `b6b1effe3f2adff7a6f2e56ba42f7bd3b51f6691`，dist `1a6846a55d39bc75a413a47cd8ae8047afc63736`。手写合成只带进共享 Zoom 文件，生产 dist 二次重建逐文件一致，Chromium 用例 39.86 秒通过。 [合成源码差异](join-on-1212-source.patch) · [浏览器 JUnit](chromium.xml)

## 重跑

在 #1212 固定父提交取 #1220 的 `src/ui/Zoom.tsx` 并运行 `npm run build`。用例核对两文件的正式 blob、工作树父版本和产物 IDs。复用已经归档的 Creator、独立色板和原生移动回放夹具，外加 #1212 PDF 元数据探针。下载原件由本地才可访问的回环服务器加载，临时下载与重新渲染保存在内存盘。

```bash
YEBAI_TEST_TEMP=/dev/shm \
YEBAI_RASTER_FIXTURE=/path/to/raster-consolidation/fixture \
YEBAI_NATIVE_FIXTURE=/path/to/native-mobile/fixture \
YEBAI_MOBILE_FIXTURE=/path/to/mobile-palette/fixture \
YEBAI_EDITABLE_FIXTURE=/path/to/editable-palette/fixture \
YEBAI_EDITABLE_SEED=/path/to/mobile-palette/fixture/seed \
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash fixture/run.sh /path/to/creator-replay /path/to/joined/ComfyArt \
  /path/to/corrected-paid-originals /path/to/palette/layout.json /path/to/new-results
```
