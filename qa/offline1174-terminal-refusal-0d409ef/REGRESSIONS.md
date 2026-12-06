# #1174 确定性拒绝与账本回归

`0d409ef76b34e4a681dab5915c1613f3f866257d` 的 239 项定向测试通过。内置代理只对已知的动画组合能力拒绝写入 `stopped / error:quote_route_refused`，所以不会继续原任务或开启付费回退。未知路由异常继续保留可重试的 `paused / error:tool`。发出的工具结果仍记录拒绝理由和每条阻止的兄弟调用。 [定向日志](refusal-terminal-regressions-final.log) · [边界测试](refusal-terminal-focused-final.log)

同一批中，等待回执仍可对旧任务结算。两次同一视频退款回执只冲减一次，模拟 `$0.12` 账本降为 `$0.00`。图片批次里单张退款使模拟 `$0.12` 账本剩 `$0.06`，另一张的费用保留。LLM 用量、运行检查点、自检和租约释放按原流程记录。 [回归测试](https://github.com/ganjmeng/ComfyArt/blob/0d409ef76b34e4a681dab5915c1613f3f866257d/tests/test_agent_budget_391.py)

托管 ACP 使用冻结的 193 项目录覆盖全部 31 个已登记动效模型。两种语言的组合拒绝均在询价前，0 Start 和 0 模型提交。兼容整包与普通单独动效仍通过。所有价格和生成均为本机替身，真实费用零。 [ACP 回执](refusal-terminal-acp-0d409ef.jsonl) · [真 Chromium 画布对照和原始请求](REPORT.md)
