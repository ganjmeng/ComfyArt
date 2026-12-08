# 显式报价、停止边界和续租的同树回归

候选 `6d5565ef23345760618d65f889c018bc22cfd943` 将 #1216 `29f8d434` 干净移植到已验证的 #1184、#1207 及三条主干门禁修复组合 `1f1eb618`。变更限于共享本地调度、报价文案和原定向测试。源码树 `8521cfa91483556c49bc57a5387479e7e59aa534`，dist 沿用 `74d0b8fd4e5b19d719248280999ebab5097191b7`。 [原支持树 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47827440710/job/146657296931) · [显式报价独立 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47976488651)

- **报价与重报 134/134**。原 118 项中，114 个测试身份逐项一致。两条退款重试用例在支持树由两条新 Start 用例接替。两条旧独立阶段答项扩为三组各含 Start 和 Cancel 的六条。另有 12 个支持树用例。保留报价状态、取消、退款、进度和旧检查点回归。 [测试 XML](focused.xml) · [身份映射](receipt.json)
- **受控停止边界 2/2**。固定中英文两种回环调度，各保留四次已接收命令。第五条先到服务端、后于回合结束才派发，均返回工具错误且未接收画布 holder。 [测试 XML](stopping.xml) · [脱敏顺序](controlled-admission.jsonl)
- **普通停止、续租及相邻回归 26/26**。内置 Agent 在模拟 150 秒的工具等待中跨越 60 秒租约，竞争接管尝试全部被拒，回合正常结束。观测到 41 次生产心跳间隔函数调用。两个普通 Claude Code S8 路径均未调用该函数。测试使用虚拟时钟与实际共享续租方法。 [测试 XML](waiting.xml) · [函数调用记录](heartbeat.jsonl)
- **原生确认和取消 1/1**。阈值为 50 积分，用户明确要求先报价。价格由本机回环固定为 10 积分。Chromium 验证一张原生确认卡，取消返回 HTTP 202 和 `user_stop:quote_declined`，画布为空。 [测试 XML](native.xml) · [原生回执](native-receipt.json)

| 等待明确确认 | 取消后空画布 |
| --- | --- |
| ![默认阈值下等待 10 积分报价确认](quote-confirmation.png) | ![取消后原生界面显示未扣费](quote-cancelled.png) |

整轮使用仅回环网络、固定规划及模拟供应商，真实供应商请求和费用为零。官方完整 Gate 退出 0。Python 单测 6557 通过、26 跳过，浏览器 215/215，Node 462 项通过。归档 ZIP 已验 SHA-256 和 CRC，17 项历史失败均未再出现。三个正式 Draft 继续使用各自精确头，正式签收待记录。 [官方完整回执](../911-goal-gates/47995823478-shared-quote-stop-lease.json) [原版运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47995823478)

## 重放

使用包含候选源码树的干净 ComfyArt checkout，安装现有 Python 测试依赖、系统 Chromium 和 C 编译器。可以通过 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH`、`COMFYART_QA_CHROMIUM` 设置已有运行环境路径。回放时保留项目安装包中的 dist。

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/comfyart-shared-confirmation-replay
```
