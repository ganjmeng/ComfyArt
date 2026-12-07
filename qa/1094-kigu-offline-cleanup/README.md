# #22 KIGU 离线矢量清理稿

直接以已归档的 Qwen 2048×2048 PNG 为参照。局部追踪两道窗框、桌角、桌沿下板、桌脚和笔筒，使用原坐标、纯白底与接近黑色的填充，省去三根笔杆和右侧孤立色块。笔筒外形及位置保留，筒口清理为一圈椭圆。处理过程没有生成请求，归档原件也不在本清理包中重复存放。 [历史实付原件和回执](https://github.com/ganjmeng/ComfyArt/tree/7705fde167cd24b344d0790c9aa794379d5ac6dc/qa/1094-kigu-exact-qwen-29950838)

2048×2048 原尺寸中，按相同阈值逐项比较，五个窗框及桌面部件的掩膜交并比为 98.38% 至 99.78%，笔筒主体为 99.59%。外侧 5% 为纯白，笔杆和孤立色块的检查区域均没有深色像素。Chromium 两次重开项目后仍校验通过，实物在 128、64 和 32 像素原大小并排展示。32 像素时窄窗框线仍变浅。本稿的验收范围是局部清理与可追溯放置，默认生成效果仍待单独审阅。

- [独立 SVG](kigu-cleanup.svg) · [2048×2048 PNG](kigu-cleanup-2048.png)
- [重开后的画布对照](native-02/01-canvas-after-reload.jpg)
- [128、64、32 像素原生对照](native-02/02-native-128-64-32.png)
- [掩膜测量](geometry.json) · [浏览器回执](native-02/receipt.json)

## 复跑

Inkscape 1.4 将 `kigu-cleanup.svg` 导出为 `kigu-cleanup-2048.png`。在本环境中两次导出字节相同。`measure.py` 使用 Pillow、NumPy 和 SciPy 读取两张 PNG 计算面积与重合度。

```bash
inkscape kigu-cleanup.svg --export-filename=kigu-cleanup-2048.png --export-width=2048 --export-height=2048
python measure.py /path/to/review-assets/qa/1094-kigu-exact-qwen-29950838/paid/supplier-original.png kigu-cleanup-2048.png geometry.json
KIGU_QA_PYTHON=/path/to/qa/python \
bash ./run.sh /path/to/clean/ComfyArt /path/to/review-assets /path/to/new-results
```

浏览器回放使用 `pin.json` 指定的原生编辑器版本、Chromium/Playwright 与共用回环夹具，默认临时目录为 `/dev/shm`。SHA 校验覆盖源图像引用、衍生图、测量结果和实测产物。
