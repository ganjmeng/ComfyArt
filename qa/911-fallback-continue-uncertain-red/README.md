# #1216 未知回执后主动继续的回归证据

精确生产包 `25c23987d68ad05931db4abc69839de7faf452e0`，树 `d027cd4cd5600db9660d12a72270e5af93f0b574`，dist `59c838c41caff245fa4fcaefdf75d43fe53c0c92`。用户在原生画布点击「继续」时，旧 Flare 请求还有待确认占位。应用接受继续，重新联系 Planner，并呈现另一张 9 积分报价卡。点击「继续」本身触发 0 次新供应商 POST。再点新报价卡「继续生成」后，应用把同一矩形、提示词和裁片作为一笔新的 Sunburst edit POST 发送。回放在收到这一笔复提后截住后续本机提交，外部请求和真实费用均为 0。

![原生画布已有待确认占位，聊天仍提供继续](pending-before-continue.jpg)

![点击继续后，旧占位仍待确认，新报 9 积分](fresh-quote-after-continue.jpg)

![确认新报价后，本机替身收到新的同范围编辑 POST](after-new-start.jpg)

| 观察步骤 | 本机证据 |
| --- | --- |
| 成本确认后的原始 Flare POST | HTTP 200 无任务 ID，工具回执 `unknown`、`possibly_billed: true`、`fallback_blocked: true`，画布任务 ID 留空 |
| 点击原生「继续」 | 继续接口 HTTP 200，重新规划，显示 9 积分报价，确认新报价前新增 POST 为 0 |
| 在新报价点「继续生成」 | 新增 1 次 Sunburst edit POST，同样的原始画布 `shape:`、矩形 `(280,190,144,120)`、提示词和 384×384 裁片，裁片 SHA-256 `0024d7bbf0644fa1313679977c71723ac58b3bff94b8cad835a784fb60562da6` |

脚本模拟 Planner 给出与原简报相同的计划。继续前后都是脚本生成的棋盘输入与 loopback 价格服务。继续后的可见报价采用已有价格，在该回放的供应商链路中无新增免费报价请求。接收第二次编辑的替身故意不分配任务 ID，留存的是复提风险证据。测试通过表示成功捕获上述行为，手动继续仍待修复。

继续入口 `api/bot.py:505–524` 根据已暂停状态开启新回合，`bot/agent_loop.py:1291–1311` 用步骤和 tool call ID 做单次调用去重。新 Planner 的同参数调用构成另一个 key，所以旧备用工具的 `fallback_blocked` 没有阻止此路。

## 精确复算

脚本需要 Linux、包含目标提交的 Git 检出、仓库 Chromium 测试依赖和 C 编译器。运行使用 `/dev/shm` 项目并限制为 loopback。

```bash
MASK_QA_PYTHON=/path/to/test-venv/bin/python \
MASK_QA_PYTHONPATH=/path/to/test-dependencies \
bash run-proof.sh /path/to/ComfyArt 25c23987d68ad05931db4abc69839de7faf452e0 /path/to/new-review-output
```

`receipt.json` 保留脱敏事件和工具状态，`normalized-comparison.json` 比对原始与复提请求，`browser.xml` 为测试结果。`sha256sum -c SHA256SUMS` 检查证据内容。
