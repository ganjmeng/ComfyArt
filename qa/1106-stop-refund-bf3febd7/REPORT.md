# #30 Stop 与退款两项回归

中间集成 `8b72e396` 的原版门禁中，E2E 215/215，UNIT 留 2 项失败。Stop 用例强制复现已收到但在轮次结束后才调度的第 5 次请求。整合 #1183/#1184 的轮次准入后，中英文两条强制轨迹都拒绝这笔迟到提交，前 4 个既有回执保留。退款用例继续要求四次提交、两次确认和两条拒绝；替身现在补足实际落板的三个形状，退款任务不生成画布资产。

组合源码 `bf3febd7b614d8b6f879ddd376f6744514aba864` 的 103 项定向检查通过。产物 `102cf29e` 与正式包装候选一致，Auto 模型表与 #1186 的正式头一致。四份已有付费原件继续保留，没有新的真实调用。

[旧门禁 E2E 215/215](https://github.com/ganjmeng/ComfyArt/actions/runs/47697716319) · [新原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47699924053) · [Stop 修前](stop-red.jsonl) · [Stop 修后](stop-green.jsonl) · [退款修前](refund-red.log) · [退款修后](refund-green.log) · [组合 103 项回归](combined.xml)
