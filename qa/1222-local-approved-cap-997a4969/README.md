# #1222 Local Agent 方向板的报价与未知回执回放

真实 Chromium 从技能广场打开 Meta 广告创意指导。回放使用冻结的 AEROBREW Mini 简报，在原生问题卡选择 Feed 4:5，再确认 75 积分。Stage 2 实际发送给 WaveSpeed 本机替身的输入为 GPT Image 2.6 Flare 单张文生图、2K、16:9，对应 2048×1152 方向板，零参考。真实供应商请求与费用均为 0。

![浏览器中的第 2 阶段 75 积分报价](final-75998797/rise/01-native-75.jpg)

![浏览器收到涨价拒绝后保留方向板并清除空白生成框](final-75998797/rise/02-repriced-no-placeholder.jpg)

截图来自 `75998797`。最终复跑候选 `997a4969` 的浏览器构建目录与截图同树，五份机器回执各自绑定最终源码和浏览器构建。旧候选 `498d983d` 拒绝了提交，缩放适应内容后仍显示空白失败框。 [旧候选截屏](old-zoom-diagnostic/rise/diagnostic.jpg) · [旧候选回执](old-zoom-diagnostic/rise/diagnostic.json)

| 精确候选的原生操作 | 供应商替身提交 | 浏览器和工具回执 |
| --- | ---: | --- |
| 确认 US$0.75 后涨至 US$1.20 | 0 | HTTP 400 `approvedQuoteChanged`。提示重新报价、保留方向板，生成占位和生成图均为 0 |
| 价格维持 US$0.75 | 1 | HTTP 200，最终询价与提交 JSON 相同，画布有一张传输测试图 |
| 降至 US$0.65 | 1 | HTTP 200，最终询价与提交 JSON 相同，画布有一张传输测试图 |
| 供应商 HTTP 200，回执缺任务 ID | 1 | HTTP 502 `noTaskId`，零轮询，画布一个待确认占位，零生成图 |
| 供应商 HTTP 503，回执缺任务 ID | 1 | HTTP 502 `noTaskId`，零轮询，画布一个待确认占位，零生成图 |

五个场景均无供应商上传。未知结果保留 `possibly_billed` 和 `fallback_blocked`。回放对一次实际模拟提交记录了两条诊断账目，分别来自供应商传输层和本地化工具层。真实费用未知时，工具层金额字段为空，本次替身费用 US$0。

最终候选的单元及进程内真实处理器测试 139 项通过，包括 HTTP 307 目标收到零次重新提交。相同负向场景在上一个候选有五项失败。此次签名审批覆盖启用阶段版位的单张无参考文生图。带参考、多图、外部客户端和真实账单需要各自验证。 [机器校验汇总](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48067604402)

## 复跑

准备精确源码、Python 测试环境、Chromium 和 C 编译器。现有仓库可直接提供工作树或 bare 仓库路径。

```bash
bash replay.sh /path/to/repo 997a4969159a4e50100539570ba8d45bd9864134 /path/to/new-output
```

临时源码、浏览器配置和数据放在 `/dev/shm`，脚本退出时清理。保留截图、每个场景的 JSON 回执和 JUnit。环境可通过 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH` 和 `COMFYART_QA_CHROMIUM` 指定。网络隔离只允许 loopback。
