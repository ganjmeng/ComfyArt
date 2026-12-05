# #990 WaveSpeed 提交失败和确认门禁

基线 `dba098212767fd629bf93165e4832c208c7506f2` 的 mock 只在模型端点返回成功时记录提交。让本地 HTTP 客户端在收到 500 后发出一份完全相同的请求，mock 实际返回两次 500，旧测试仍通过。[基线请求及响应](baseline-duplicate-post.json) · [基线日志](baseline.log)

提交 `118ebbec122132624c467a542ceea6b7496ac050` 在 mock 选择响应之前记录每次模型 POST。真实应用接口在未达到提交条件时返回 409，仅发送一次报价请求，没有模型 POST 或文件上传。模拟供应商故障时，一次模型 POST 返回 500，应用返回 502。对照反例发送两次相同的模型 POST，应用仍返回相同的 502，但新断言会明确报出多出一次请求。HTTP 错误本身无法确认真实供应商是否扣费。[门禁请求](candidate-preflight-409.json) · [单次失败请求](candidate-single-500.json) · [重复失败请求](candidate-duplicate-500.json) · [反例断言日志](candidate-negative.log)

本地 WaveSpeed、账本和文本输出组共 135 项通过。现有 Chromium 评论编辑确认流程 1 项通过，截图显示该流程中的确认弹窗，供界面参考。上面的提交次数由 HTTP 记录证明。[测试组日志](suite.log) · [Chromium 日志](chromium.log) · [确认界面](e2e-04-cost-zh.png)

同一提交的 Chromium 评论编辑流程还复现了真正的接口错误。本机供应商 mock 在收到一次编辑 POST 后返回 500，真实应用接口 `/run` 返回 502，画布显示“任务没能完成，请检查输入后再试。”，并保留原图。这一流程另有 1 项测试通过。[实际错误截图](e2e-05-failed-zh.png) · [提示近景](actual-502-ui-crop.png) · [完整请求与响应](actual-502-ui.json) · [Chromium 日志](browser-failure.log)

独立复审的同一夹具收到一次 HTTP 500 和两次 HTTP 200，共三次模型 POST。两次成功请求的任务号和轮询下载分别对应各自输出。WaveSpeed 测试文件 86 项通过。 [完整请求](independent-118ebbe-mixed-wire.json) · [独立日志](independent-118ebbe-wavespeed.log)

## 复现

在对应仓库工作树根目录运行，设置 `GATE=1`。脚本面向本机模拟服务。

- 基线运行 `GATE=1 python /path/to/publish/baseline_attempt_probe.py`。
- 修订正例运行 `GATE=1 python /path/to/publish/capture_attempts.py`。
- 修订反例运行 `GATE=1 python /path/to/publish/capture_attempts.py --repeat`，预期退出码为 1，并报告额外的模型请求。
- 确认界面运行 `GATE=1 CA_COMMENT_SHOTS=/tmp/confirmation-ui python /path/to/publish/local_chromium.py -q tests/test_e2e_comment_edit.py::test_cost_dialog_decline_sends_nothing_accept_submits`。
- 失败界面运行 `GATE=1 CA_COMMENT_SHOTS=/tmp/failure-ui python /path/to/publish/capture_failure_ui.py`。
