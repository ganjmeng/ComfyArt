# #1156 已批准图片提交的请求体校验

固定候选 `01b3ac9a32fce81960ee2acc5c82dd275164f91d`，基于 main `9db927553255a86a232e4efd698da977db7cac9e`。复审在上一个候选实证，最终目录保留获批模型 ID 而请求字段不可用时，模拟供应商仍会收到空 JSON。目录描述存在、但字段映射不产生任何请求字段时也能复现。

- 缺少可用字段描述时，在素材准备阶段前拒绝。
- 合法描述最后也映射为空时，在记录提交次数和发送生成 POST 前拒绝。
- 拒绝明确返回 HTTP 409、`approved_model_changed` 和 `charged_usd=0`。合法的不带 prompt 的参考图编辑仍使用有效字段提交。未携带获批模型的既有调用保持原合同。

124 项离线通过，包含 Hermes 和 DeepSeek Harness 实际 ACP 子进程及本机 HTTP。Chromium 正例从冷目录报价 Start 后使用同一 Flare Edit 模型，只进行一次合成参考上传和一次模拟生成，画布落图 2048×1366。真实供应商调用和费用均为零。

![同头 Chromium 的合成参考编辑结果](synthetic-edit-canvas.png)

[124 项测试](01b3ac9-focused-acp-wavespeed.log) · [旧头空请求负例](wire-negative.log) · [Chromium 路由](synthetic-edit-route.json) · [前端包差异与关键词检查](dist-proof.log)
