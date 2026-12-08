# #1222 Local Agent 重新报价的原生确认

默认 75 积分报价已确认，供应商针对最终双内容参考请求返回 120 积分。基线 `15cec8ec` 产生零生成提交，但界面缺少新确认。精确候选 `1883e2f3` 退役旧卡，使用既有报价 UI 在同一会话显示 120 积分新卡和独立确认。两份 PNG 是用于审核传输的合成色样，真实供应商花费 US$0。

| 前一候选的涨价提示 | 新候选的 120 积分确认 |
| --- | --- |
| ![旧版本退役原报价后未显示新确认](baseline/diagnostic.png) | ![同一会话的新价格原生确认卡](chromium/03-fresh-120-quote.png) |

| 操作 | 模拟供应商 POST | 再确认后的状态 |
| --- | ---: | --- |
| 取消 | 0 | 无第二轮上传，占位和交付均为零 |
| 确认 120，最终价格持平 | 1 | 原顺序和字节复核，实际询价和提交 JSON 一致，画布有一张运输测试图 |
| 确认 120，供应商再次涨到 145 | 0 | 结束本次尝试，第三张报价卡和生成占位均为零 |
| 确认后供应商 503 且缺任务 ID | 1 | 零轮询，一个待确认占位、一条未知诊断，禁止继续 |

![确认新报价后的单次提交测试画布](chromium/04-after-second-decision.png)

![无任务编号时的待确认占位和暂停摘要](chromium/05-waiting-for-supplier.png)

精确候选通过 260 项定向测试、7 项额外报价和请求变更测试及 4 项 Chromium。接着运行同一源码树的官方原版 Gate。本次覆盖 Local Agent 已确认的单张版位内容参考。实际供应商扣费、多张、外部客户端及其他参考模式保留各自验证范围。 [机器回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48076747421)

## 复跑

```bash
bash replay.sh /path/to/checkout 1883e2f367bab504e51a4fb9bf2c2d7ac2f6c4a2 /path/to/new-output
bash replay.sh /path/to/checkout 15cec8ec654ee1364d00e0baee5a3819fefd376b /path/to/baseline -k cancel
```

额外七项用例用 `extra/cases.patch` 应用到精确候选的隔离测试树，再选 `tests/test_local_placement_refs.py -k extra`。原版 Gate 中的已提交回归用例随候选代码签入。
