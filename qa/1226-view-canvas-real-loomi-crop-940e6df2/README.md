# Loomi Studio · 固定候选裁切复验

沿用 #29 真实可编辑画板，将相同浏览器夹具复跑在修正后的精确提交 `940e6df2e7a69820cd85f102ce93c4de076650bd`、tree `abcf72a5a319234b97490f47edd2c2960aaba8ff` 和 dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。一次本机 Chromium 通过，关闭重开后的三种预览均与首次请求逐字节一致，未发供应商报价、上传或提交。 [回执](receipt.json) · [JUnit](browser.xml) · [第一次真画板证据](https://github.com/ganjmeng/ComfyArt/tree/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32)

三张现存归档裁片和组合图都通过 `cmp` 字节比较，可复用同一组图。1546×423 来自实际 2560×1440 1× PNG 的 [507,508,2053,931) 裁片，RGB 零差。320×88 和 390×107 与独立对该 1× PNG 运行 Chromium Canvas 的结果也 RGB 零差。先预览的画板仍没有 `meta.exported`，正式本机导出一次并关闭重开后，预览保留原交付记录。

| 现存归档 | 修正候选复跑的 SHA-256 |
| --- | --- |
| [1546×423 PNG](https://github.com/ganjmeng/ComfyArt/blob/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-1546.png) | `bdc342a642b65271d4f08eceea7eb4208c5cabddee6e90ab024295cb8e18bb35` |
| [320×88 PNG](https://github.com/ganjmeng/ComfyArt/blob/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-320.png) | `b3bedb26b551d7389bcae2a519cf711bdbacbe8bc093841853051e0bfa9c16e4` |
| [390×107 PNG](https://github.com/ganjmeng/ComfyArt/blob/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-390.png) | `5ceecf9c0f94571d151d9109182e1d7a27a735006572ef8e3ed3a9706f15ee5e` |
| [嵌图 PNG](https://github.com/ganjmeng/ComfyArt/blob/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/loomi-mcp-crop-comparison.png) | `8dbf603209975f5fa7ae1365d5a2a43866dd1fdc50d3907670c72e532734e31f` |

画板来自 Lovart 历史 A/A 无字真图和 ComfyArt 三层可编辑文案。实际右侧方向未选，YouTube 发布裁切与终稿待验。

## 复跑

使用上述精确检出及已有系统 Chromium、Playwright、Pillow、pytest、C 编译器。启动器清空凭据并仅允许本机回环。

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/loomi-real-crop-fixed /workspace/scratch/comfyart-911-frozen-evidence
sha256sum -c SHA256SUMS
```
