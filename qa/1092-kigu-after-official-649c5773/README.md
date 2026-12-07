# #21 KIGU 首阶段真实报价

Lovart 冻结同一木语工坊（KIGU）白橡木桌文字简报、B/B/A 三答及三个实际付费阶段。ComfyArt 先从无来源的 After 开始，固定 Flare T2I 1:1 2K 与有效提示。后续 Before 需引用首图，Final 需依次锁定 After 与 Before，另行确认和验收。 [Lovart 原件](https://github.com/ganjmeng/ComfyArt/tree/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart) · [精确版本](fixture/pin.json) · [原生三段回测](../1092-kigu-before-after/README.md)

649c5773 在 cc678f3d 上仅叠加共享续租修正，前端产物同 SHA。Chromium 的回环长等待为 105 秒，以 60 秒租期成功续租六次；形状和图档散列核对一致，图为回环样本。 [长等待回执](native-long/evidence.json) · [共享续租单测](fixture/heartbeat-unit.xml)

原生报价卡读取官方价格 US$0.09，随后 Cancel。官方账户扣款 0，零 Start、零供应商任务和上传，零画布交付。实际 After 图尚未生成。 [原生官方报价和账务](native-official/evidence.json) · [无扣费取消截图](native-official/03-native-cancelled.png)

![KIGU 无来源 After 原生官方报价](native-official/02-native-quote.png)
