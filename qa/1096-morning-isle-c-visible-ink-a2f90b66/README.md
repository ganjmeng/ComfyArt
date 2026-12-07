# #23 C 案裁切可见油墨修补

同一底图、同一 C 案浏览器蒙版和 384×384 裁切。提示根据供应商实际收到的瓶标裁切，逐一明确擦除山海徽、下方中英文品名、净含量 330 mL 和短横，保留上方双语字标、米色纸面渐变及瓶身原光线。一次原生确认、一次裁切上传、一个 Sunburst Edit 1K 1:1 任务。报价、Usage 与账户实扣均为 **US$0.0585**。 [首轮小裁切失败对照](../1096-morning-isle-c-label-a2f90b66/README.md) · [次轮官方回执](live/live-inpaint-receipt.json)

![C 瓶标底图和两次真图实付修补](live/c-visible-ink-comparison.jpg)

独立审图通过 C 案，去除全部额外印墨，原双语字标、纸边、光影连续，选区外 0 像素变化。固定的 1233 个干净纸面边界样点上，跨线 p90 由首轮单裁切的 27.57 降至 **4.79** 灰阶。此结果限 C 案。 [固定蒙版](live/browser-mask.png) · [像素差](live/pixel-invariants.json) · [纸面采样](live/c-paper-boundary.json)

供应商 1024×1024 原件 `565be2b9`，原生回贴整板 1568×2352 `8b08c437`。使用该付费原件零费原生回放，应用输出逐字节相同。 [供应商裁切](live/supplier-crop-result.png) · [原生整板](live/canvas-paste-final.png) · [回放回执](replay/successful-c-replay-evidence.json)
