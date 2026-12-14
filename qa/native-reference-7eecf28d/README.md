# Reference 原尺寸画板交付 · #1113 / #1075

在 main 7eecf28d 用三份已有 PNG 复验。每份先从 Reference 放到画布，再从原资产创建一个等像素的可编辑画板。**三份画板的导出尺寸和 RGBA 都与各自源图相同。** 重启 Chromium 后重新导出，前后 PNG 字节相同。该流程保留原来的 400 宽图层。

| 原件 | 画布宽 | 预览报告的源尺寸 | get_canvas.pixels 与实际导出 |
|---|---:|---|---|
| [白墙 02](../1113-cold-7eecf28d/README.md) | 400 | 未提供 | 3584×4800 |
| 咖啡器具 ComfyArt | 400 | 1664×2224 | 1664×2224 |
| 咖啡器具 Lovart | 400 | 1344×2016 | 1344×2016 |

1. Reference 上传，选择「放到画布」。用 view_canvas 预览。3584×4800 超过 4096² 的裁剪预览上限，概览没有 source_width 和 source_height。
2. 从 get_canvas 的图像记录读取 pixels。按此尺寸 create_frame，再用 place_image 复用相同资产，全幅放置，起点 (0,0)。核对两个缩放值均为 1。
3. 用 export_artboard 导出，核对回执摘要、下载和解码像素。保持测试服务运行，重启浏览器后再次导出。直接导出原来 400 宽的图层仍按显示尺寸。需要原始编码文件请用灯箱下载。

本轮通过真实浏览器和 MCP 执行固定操作，ComfyUI 宿主是测试替身。未调用生成或线上规划器。结果只覆盖这三份完整 PNG，不外推到文字、滤镜或多图层合成。

## #1075 历史付费原件盲检

[归档及原简报](../1077-style-transfer-originals/README.md) · [任务与后续试稿记录](https://github.com/ganjmeng/ComfyArt/issues/1075)

> 把这张风格参考图的视觉风格完整迁移到新主体：一台复古黄铜与磨砂黑配色的手冲咖啡壶和滤杯，放在窗边木桌上，旁边有一只陶土咖啡杯，保持纯视觉画面、不要添加任何文字。

参考 | ComfyArt | Lovart
---|---|---
![纸鹤](../../911/style-transfer/style-ref-original.png) | ![ComfyArt](../pr1077-b8219f1f/originals/01-ws_7cf2267e0789_0.png) | ![Lovart](../../911/style-transfer/lovart/stage1-raw-1.png)

两位 6.3 Astra 以相反顺序查看匿名等比预览，参考宽 660，先判 240 再判 960。两档均两票选 Lovart，理由集中在纸白留空、深蓝折面、赭金套印。ComfyArt 的赤陶杯更清楚，窗框、木纹与底部阴影分散注意力。两人都指出 Lovart 壶嘴与滤杯叠接。下次比较可重点看背景简化后是否仍能读出窗与木桌，壶嘴和滤杯之间能否保留可见纸白。

本轮仅针对历史原件。当前工作区未找到后续原生修订版、圆日稿或窗光稿的可核验原件，不将其列为此次盲评候选。未新增签收或配对。

## 复跑

使用[共享测试环境](../1086-cold-2b7bcb1f/README.md)。从本目录运行，REPO 为干净的应用检出，ASSETS 是 review-assets 根目录，OUT 是全新目录，均为绝对路径。首次试跑遗漏测试宿主 MCP 开关，补齐后 3 例通过。verify.py 独立复查 4 个输入、6 份导出和换序票据。

```sh
mkdir fixture
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c} fixture/
cp reopen.py fixture/
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python verify.py "$ASSETS" "$OUT" > "$OUT/verified.json"
```
