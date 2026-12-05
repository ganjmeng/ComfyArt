# ACP 与内置 Agent 的共享报价整合复验

本地整合提交 `b1c3bda78d19fe2b1abb9e0c8459499d9521ebfd` 的两个父提交分别是 #1156 `01b3ac9a32fce81960ee2acc5c82dd275164f91d` 与 #1160 `31029f3216d9084c1c73b5aec78ee6dc10dcd684`。本次整合用于复验，两个送审分支各自保留其精确提交。

在同一 `record_image_approval` 中保留已获批模型、单价和阶段来源。内置 Agent 在自动生成候选阶段时留下隐式来源，继续通过已有账本识别此前已使用的行。ACP 入口保持显式 `quote_plan` 和本机 Start，然后复用同一套预留、扣费和回执恢复。

96 项定向通过，覆盖两个本机 ACP 子进程、HTTP Start、退款和回放。三阶段的独立复验在连续执行和断点恢复后均为 2、1、1 项，旧画板只提交一次。真实供应商调用和费用为零。 [测试日志](b1c3bda-smoke.log) · [独立三阶段记录](b1c3bda-built-in-implicit.log)

[ACP 冷目录编辑截图](https://github.com/ganjmeng/ComfyArt/blob/486d2374de09c77825fad5973712dcdefca4e2d3/qa/offline1156-request-schema-01b3ac9/REVIEW.md) · [同一品牌 brief 跨阶段前后截图](https://github.com/ganjmeng/ComfyArt/blob/be1af143c2fbc6d7b8bef99c2c70ef7d10ea9cd1/qa/offline1159-cross-stage-31029f3/REVIEW.md)
