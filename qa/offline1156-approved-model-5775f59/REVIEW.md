# #1156 冷目录下的报价模型与实际提交一致

候选 `5775f59c35f690623ee2d243621f320e989e73fe` 基于主干 `9db9275`。在旧候选 `aebfbef`，冷目录时卡片报 Recraft V3，后续首次估价加载目录后，等价的 Flare 可以使用同一批准。修补后，公共报价先加载所需尺寸目录，审批行持久化实际计价模型。ACP 在付费准入、画布转发、浏览器请求和 WaveSpeed 外发处核对选定模型。

同价或较低价的替代模型均要求重新报价。已预留后才发现不匹配时，回执明确标记未提交、未扣费。旧检查点仍可回放已记录结果，新的提交须有明确模型的 Start。

412 项定向回归和 GitHub Actions 通过。Chromium 验证文本生图的前端和 WaveSpeed 拒绝路径。参考图编辑又走实际本机 MCP、Start、浏览器、WaveSpeed 和 SQLite。报价、浏览器请求及模拟供应商均使用 GPT Image 2.6 Flare Edit；一个合成参考上传一次、模拟提交一次并放到画布。真实供应商请求和费用均为零。

![Chromium 中的合成参考与 Flare 编辑结果](synthetic-edit-canvas.png)

[412 项测试](final-route-5775f59.log) · [浏览器编辑记录](synthetic-edit-route.json) · [Chromium 日志](chromium-image-edit.log) · [GitHub Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47561086022/job/145802277073)
