# #1222 未知供应商回执的单条诊断

同一受保护的请求在供应商传输层及 Local Agent 用同一个提交标识保存诊断。提供方响应较晚时，其原因和报价会补全已有记录。报价存入 `quoted_usd`，未确认的实际费用保持 `cost_usd:null`。

| 验证 | 原候选 `997a4969` | 隔离候选 `15744a2a` |
| --- | --- | --- |
| Local → 画布 → 供应商缺任务 ID | Chromium 两项失败，HTTP 200 和 503 各一条供应商请求，各有两条诊断 | 两例均为一次模拟 POST、零轮询、一个结果待确认占位和一条诊断。报价 US$0.75，实扣为空 |
| 涨价、持平、降价与回执处理 | 五个旧行为有独立原生证据 | 五个 Chromium 通过 |
| 同一简报、模型及价格的并发请求 | 同一中文回执导致两层分别记账 | 两个并发请求各一条，先写 Local 或先写供应商均通过 |

定向测试 151 项通过。基线的中文待确认诊断另有一条 Python 红例。供应商使用本机替身，费用 US$0。截图附在 [PR #1223](https://github.com/ganjmeng/ComfyArt/pull/1223)。浏览器构建与已归档截图同树。真实供应商账单仍待核对。 [固化回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48069717494)

从准确的候选源树复跑五个 Chromium 场景，运行环境需有 Python 依赖、Chromium、C 编译器和可访问的本机回环。

```bash
bash replay.sh /path/to/repo 15744a2a2fbe32e00062b8517a9ed82fb1bd1f2e /path/to/new-output
```
