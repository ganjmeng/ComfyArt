# #21 KIGU 首阶段真实报价

Lovart 冻结同一木语工坊（KIGU）白橡木桌文字简报、B/B/A 三答及三个实际付费阶段。ComfyArt 先从无来源的 After 开始，固定 Flare T2I 1:1 2K 与有效提示。后续 Before 需引用首图，Final 需依次锁定 After 与 Before，另行确认和验收。 [Lovart 原件](https://github.com/ganjmeng/ComfyArt/tree/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart) · [精确版本](fixture/pin.json) · [原生三段回测](../1092-kigu-before-after/README.md)

649c5773 在 cc678f3d 上仅叠加共享续租修正，前端产物同 SHA。Chromium 的回环长等待为 105 秒，以 60 秒租期成功续租六次；形状和图档散列核对一致，图为回环样本。 [长等待回执](native-long/evidence.json) · [共享续租单测](fixture/heartbeat-unit.xml)

原生报价卡读取官方价格 US$0.09，随后 Cancel。官方账户扣款 0，零 Start、零供应商任务和上传，零画布交付。实际 After 图尚未生成。 [原生官方报价和账务](native-official/evidence.json) · [无扣费取消截图](native-official/03-native-cancelled.png)

![KIGU 无来源 After 原生官方报价](native-official/02-native-quote.png)

## After 同简报真实生成与审图

一次原生 Start，0 张来源图、0 次上传，WaveSpeed 一次任务 `ac22fa4de76840f388b7372f41096ee9`。报价、Usage 和账户实扣均为 **US$0.09**。原供应商 PNG 与画布下载同 SHA-256 `985c135e6feb90389dd21dd439919cb37d8ed398afe4182671d6887c6fe38752`。请求规格 2048×2048，实际 1920×1920，保留原件和尺寸反例。 [直接回执](native-live/evidence.json) · [供应商原图](native-live/supplier-original.png) · [画布原图](native-live/canvas-original.png)

双审确认暖色白橡木、左窗侧光及右后方陶瓷笔筒成立。Lovart 更接近斜角桌面细节照，右侧更正、更宽，椅背和书架进入画面。After 尺寸暂缓，第二阶段报价为零，后续同机位、同光线和同道具匹配待验。

![KIGU Lovart 与 ComfyArt 实付 After，注明实际尺寸](review/kigu-after-comparison.jpg)

![单次付费真实 After 已落原生画布](native-live/03-native-after-anchor.png)

精确 Chromium 负例再次以同一实际付费原件完成回放。浏览器请求 2048×2048，供应商与画布原件均验证为 1920×1920，逐字节一致，无第二阶段报价或新支出。 [固定脚本和负例回执](raw-size-replay/README.md)
