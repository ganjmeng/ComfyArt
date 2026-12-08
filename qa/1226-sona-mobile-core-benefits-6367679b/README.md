# SONA Mini 2 · 手机核心卖点静态画板

先对照 #26 同一简报和答项 B/C/A 的实付核心卖点原件。Lovart 的 2048×1152 原板以产品剖面、正面音箱及续航线稿组成技术图组。ComfyArt 的 2560×1440 原板以金属叠片、环绕声波和电池符号组织同三项卖点。右侧手机画板复用已付 ComfyArt 原图的三个裁片，并沿用已验收首屏的冷灰色系。两个横版原件保留原始字节。[Lovart 核心卖点原件](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-03.png) · [ComfyArt 实付原件及合同](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/README.md) · [共享色系](https://github.com/ganjmeng/ComfyArt/tree/0b13a573af1b5810a8dd8598d11e207552c91137/qa/1109-sona-native-hero)

![两张同案实付原图和新手机画板，三列均按 390 px 宽展示](lovart-paid-native-core-benefits.jpg)

| 宽度 | ComfyArt 实付横板中文墨高 | 新画板中文墨高 | 实付横板英文墨高 | 新画板英文墨高 |
| --- | --- | --- | --- | --- |
| 390 px | 9 / 10 / 9 px | 26 / 26 / 26 px | 6 / 5 / 6 px | 20、15 / 15 / 21 px |
| 320 px | 8 / 8 / 8 px | 21 / 21 / 20 px | 5 / 4 / 5 px | 16、12 / 12 / 17 px |

按铝镁合金、360°、24 小时的顺序记录，铝镁合金英文断成两行。墨高用相同灰度门槛 128 测量，原生文本再用无字导出隔离。六组卖点使用可编辑文字，中文声明对比 16.83:1，英文 7.81:1。左侧横版在 390 px 下三条中文卖点墨高为 7、7、6 px，其英文眉题未触及该灰度门槛。320 px 数据取自同一 PNG 等比缩放。本轮独立画板为 390×1152 的静态 PNG，真实响应式站点、Lovart 原生手机稿和默认 Agent 自动交付另有验收范围。

![重开后的原生画布，三个真实产品裁片和可编辑标题](native-benefits-reopened.jpg)

从真实画布文件入口导入已付 PNG，三个图像对象复用同一个资产，各自使用原生裁切几何，保留旋钮、网罩、底圈标识和该项示意。`6367679b` 夹具直接使用原生图像模型来设置裁切，建框、背景、文字和改字走公共画布工具。改写「360° 全向声场」后，差异限定于 `[36,509,234,535)`，三处商品画面零像素变化。保存重开后改字仍在同一层，恢复原文并重开再次点击应用的 1× 下载，PNG 同 SHA-256 `28c9525fdd5933879ff4756c46c5ac2c7d754a8f0fd3726896f961d75f4c1ed8`。原图重新读取的 SHA `fe91c4b178b5fa6b65c9255c31f88a395794338819a0ec4fff5d751e5007c58f` 保持一致。两次独立 Chromium、零供应商询价、提交及新增费用。[1× 验收 PNG](sona-core-benefits-390.png) · [量测和重开回执](receipt.json)

100% 画布截图中的三个图层均加载了 256×144 的整图缩略，裁切后网罩和字标在画布预览偏软。1× PNG 使用原件渲染，清晰度以实际下载复核为准。此回放单独留存两种证据。[第一次 Chromium](run-05-chromium.xml) · [第二次 Chromium](run-06-chromium.xml)

