# SONA Mini 2 · 桌面首屏的原生投影尾部试排

以同源可编辑首屏为阶段对照。Lovart 图取官方 2560×1440 PNG 中的 1280×720 画板区域，四幅首屏统一按 640px 宽显示。ComfyArt 三幅分别是已经归档的中性底稿、上轮整条竖边渐变、这轮原生局部径向试排。原始产品照片 SHA-256 为 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`。 [Lovart 同源原件与阶段回执](https://github.com/ganjmeng/ComfyArt/blob/fcbff63e47592136ec62957f972059f3b20f7c14/qa/1226-sona-same-source-editable-and-gradient/replay/receipt.json) · [上轮真图与试排](https://github.com/ganjmeng/ComfyArt/tree/1c7918546ab1beec82b5070ed3dad47f2af781ee/qa/1226-sona-photo-inset)

![Lovart 实交首屏和 ComfyArt 三份真实原生导出](visual/sona-shadow-four-up.jpg)

添加一个局部可编辑径向椭圆和一个纸色保护矩形，保留照片直角边界以及右侧留白。原照片形状、源资产字节和 17 个文字记录保持一致。相对同列上下桌面带内插亮度，尾端亮度差中位数由 27.07 降至 11.26。实际改变 6,760 个 RGBA 像素，均在批准范围 `[1168,404,1252,516)`，商品区域、右侧留白及范围外像素零差。 [量测与坐标](visual/shadow-screen.json) · [原生操作、像素与账务](native/exact-01/receipt.json)

![同一实际照片边缘，原稿、旧竖条和新局部径向试排](visual/sona-shadow-detail.jpg)

独立审图给出局部通过。640px 下，尾部过渡较轻，原照片方边清楚。2× 近景仍可见末段略平缓，未出现明显的整高淡条、亮斑或突兀接缝。Lovart 更宽的整体光场和留白仍有差异，两案原件之外的自然投影衰减继续 HOLD。四份源图按锚图和首屏分别冻结摘要、坐标和右缘数据。 [四张原件边缘回执](source/README.md)

精确源码 `4979982438716ca0af63fd257061ecaa30d119e0`，tree `b4918bd4a1617a19e22850bf54dacd48c2b7a636`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。原生 1× 和冷重开后工具栏下载均为 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`，删除两层恢复原稿 `daf15e91`。本轮原生回放新增供应商请求、报价、上传、生成及费用均为零。 [候选原生 PNG](native/exact-01/after-1x.png) · [候选 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48250875764)

## 复跑

使用同一精确检出、已安装的仓库依赖、Chromium、Pillow、NumPy、Playwright 和 C 编译器。将已有且通过 SHA 校验的 2224×1664 产品原图作为第三个参数。可用 `SONA_TEST_PYTHON` 与 `SONA_TEST_PYTHONPATH` 指定本机测试环境。

```bash
bash native/run.sh /path/to/ComfyArt /tmp/sona-shadow-replay /path/to/supplier-anchor.png
sha256sum -c SHA256SUMS
```

运行 `visual/review_shadow.py --help` 可查看从四张真实导出重建对照图的参数。原件边界的量测可依照 [source/README.md](source/README.md) 单独复跑。
