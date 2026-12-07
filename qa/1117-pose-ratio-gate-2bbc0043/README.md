# #1117 第 35 项比例断言修正与同产物复核

前候选 `0e14067f` 的正式 Gate 有 17 个与历史主干完全相同的失败名称和 1 个新增纯单测，E2E 无新增。新增测试仍把未经画幅确认的姿势请求当成固定像素画布。此前目标明确取消该占位默认值。 [官方归档校验](previous/connector-manifest.json) · [逐名差异](previous/connector-comparison.json) · [新增失败堆栈](previous/connector-new-case.txt)

当前草稿头 `2bbc0043` 只修改该测试。它分别核对未选画幅不填宽高、显式 3:4 得到 1536×2048。产物树仍为 `e9e871a0`。754 项定向检查全绿，真实付费四原件与单槽补拍分别在当前候选断网重新落板，五个原件 SHA 一致，新增费用 US$0。 [候选固定记录](candidate-size-pin.txt) · [回归](ratio-regression.xml) · [四槽](originals/receipt.json) · [单槽](replacement/receipt.json)

完整门禁正在以当前候选及同一产物的主干修复组合重新验证。 [精确候选门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47796937180) · [同产物对照门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47796937668)
