# 木语工坊 #21 Before 真实目录与一引用接续

共享模型适配 Draft #1209 的 `b013b651` 只增加 Seedream v4.5 Edit 这一型号的隐藏尺寸映射。当前官方 schema 明确把自由 `width*height` 字段标为 `x-hidden:true`，旧候选按原保护在价格请求前停止。其他模型和其他隐藏字段继续沿用原规则。真实 schema 回归和包装/尺寸相关定向测试 642 项通过。#21 原生候选 `7e20216f` 保留此前的前端产物。 [正式目录早期停止证据](../shared-reference-edit-da4354dc-a83c6eb0/official-block/selected-catalog-schema.json) · [通过回归](adapter/green-main.xml)

唯一输入为首锚验收的 2048×2048 JPEG，SHA-256 `b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782`。正式价格 US$0.04，原生 Cancel 核验钱包差 0，执行、上传和后续报价均为 0。同一官方报价回执的 SHA 用于零费用原生放行演练，验证一次原生 Start、两次相同价格、同一字节的唯一上传和 2048² 落图。 [已验收首锚](../1092-kigu-after-clean-scene-649c5773/README.md) · [正式取消回执](official/evidence.json) · [同报价放行演练](release-dry/evidence.json)

![ComfyArt 唯一原件绑定与正式报价](official/02-quote-1.png)

## 第一张实付 Before

原生一次 Start、一次唯一 After 原件提交，真实输出 2048×2048 JPEG，供应商 Usage 和钱包实扣各 US$0.04。原件与原生画布下载同 SHA-256 `ad96f97b4410a6f363141068aeb029649a2b03b15352e1252f7427273d4b4609`。Final 的报价与任务为零。 [原生付费回执](live/evidence.json) · [实付原件](live/supplier-original.jpg)

独立审图确认左窗、桌沿、笔筒和三支铅笔保持同一构图，水渍环印及划痕可见。颜色和改动范围仍暂缓，台面大片变暗，桌裙和桌腿也变黑，违背只翻新同一浅橡木台面的公平对比。保留为真实反例，暂缓使用本张作为 Final 参考。

![双审通过的 After 和第一次实付 Before](review/native-pair/native-after-before.jpg)

![Lovart 冻结 Before 与 ComfyArt 实付 Before](review/lovart/lovart-before-compare.jpg)
