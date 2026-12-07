# #21 KIGU After 显式 2048 × 2048 复测

保留同一原文简报及 B/B/A。前一张实付 Flare 方向的实测输出为 1920 × 1920，且构图过宽。用现有公用模型路由选择 Seedream v4.5，单张无参考图，供应商报价 `size=2048*2048`。提示明确斜角近景、左窗侧光、紧凑桌面和右侧笔筒。 [原反例与双审](../1092-kigu-after-official-649c5773/README.md) · [固定范围与有效提示散列](fixture/scenario.json)

原生 Cancel 和 Start 回环各通过一次，模型 ID 与供应商大小参数已核对。官方 Cancel 路径读取 US$0.04 后取消，账户实扣、供应商任务、上传和画布交付均为零。 [真实报价回执](official/evidence.json) · [回环 Start](start-dry/evidence.json)

## 真图与双审

原生报价及确认后复价均为 US$0.04，发出一个任务 `fafceac9e98b4fc5bc3ce6c503a0b5c9`。供应商 Usage 记录 US$0.04。浏览器运行在落板前失败，原测试下载守栏只接受 PNG。随后只读查询原任务并直接保全同一任务的供应商原件，实测为 **2048×2048 JPEG**，SHA-256 `fc9b9d65ff5f27ab90d282714140adccecb66bc5152427443ceb27c2eb19d918`，无新提交。 [失败运行保全](native-live/evidence.json) · [同一任务只读恢复](native-live/read-only-recovery.json) · [真实原件](native-live/supplier-recovered-original.jpg)

实际像素通过。斜角取景比上轮接近参考图，但提示中的「右上角固定」让笔筒被挂到墙上。墙面占比偏高，侧光主要落在墙上，桌裙加入了布帘。After 仍暂缓，Before/Final 尚未生成。复测应保留原构图要求，同时明确笔筒平底落在桌面右后方、与木板接触，画面去掉壁挂和布帘。

![木语工坊 Lovart 原图和 Seedream 已付任务的实际原件](review/kigu-after-comparison.jpg)

Before 的合成锚点回环验证一次确认、按同一字节上传一张参考图及一次生成后停手。当前共享引用图路径选择默认 Flare Edit，之后仍需精确尺寸路由验收。 [合成锚点接续回归及面向真实场景的提示修订](before-fixture/README.md)

同一真实 JPEG 随后通过原生 Chromium 回环。供应商响应和画布原生下载的媒体类型均为 image/jpeg，应用解码 2048×2048。原件与画布字节逐一匹配恢复任务的 SHA-256，无新供应商调用。初次真实运行的失败及壁挂笔筒仍保留为反例。 [JPEG 原生回放](jpeg-replay/replay-03/jpeg-replay-evidence.json)
