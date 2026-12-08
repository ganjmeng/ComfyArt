# #1222 生成失败行的用户说明

精确候选 `15cec8ec` 将聊天时间线显示给用户的失败说明与模型继续回合使用的指令分开。模型仍收到不能重复提交的约束。涨价和供应商 503 缺 ID 两个 Chromium 场景均通过，基线 `fb75c093` 两项均在用户可见行显示模型指令。定向测试由三红转三绿，另有 110 项相邻回归通过。支付与提交次数复核保持一致，实际费用 US$0。

| 前一候选 | 文案修复候选 |
| --- | --- |
| ![涨价失败行包含模型指令](chromium/before.jpg) | ![涨价失败行只保留面向用户的原因](chromium/after.jpg) |

当前涨价后会显示重新报价提示，新的价格确认卡仍待实现。 [逐项回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48074053436)

```bash
bash replay.sh /path/to/checkout 15cec8ec654ee1364d00e0baee5a3819fefd376b /path/to/new-output -k 'rise or provider-503'
```
