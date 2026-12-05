# #1160 严格报价拒绝的完成记录

候选 `c7a80f5a34fddbfff2555fc31d092f6172e55aee`，直接基于 `31029f3216d9084c1c73b5aec78ee6dc10dcd684`。两条共享调度路径在报价范围外拒绝付费调用时继续发出错误事件和工具结果，完成记录按实际获准执行的步骤更新。前端 `dist` 树保持一致。 [提交与打包树](revision.log)

| 场景 | 修复前完成记录 | 修复后完成记录 |
| --- | --- | --- |
| 上一条消息已批准 A，下一条提出 B 和 A | 生成图像、生成图像 | 生成图像 |
| 同一条消息报价 A 并提出 B 和 A | 确认费用、生成图像、生成图像 | 确认费用、生成图像 |

两种顺序都在模型工具记录里保留 B 的拒绝原因。模拟供应商均只收到 A，账本只有一份获批预留。两项回归在父提交失败，候选通过 212 项定向测试，涵盖批准、失败重试、退款、恢复和回执回放。 [原测试结果](baseline-tests.log) · [新测试结果](candidate-tests.log) · [修复前记录](strict-before.jsonl) · [修复后记录](strict-after.jsonl)

另用同一品牌 brief 在实际本机 Chromium 复验阶段报价。三张报价卡分别为 1、3、4 项，三次真实本机 Start 返回 202，模拟供应商最终收到 8 个不同画板。真实供应商调用及费用为零。 [浏览器日志](chromium.log) · [报价记录](brand-stage-summary.json) · [模拟请求](brand-stage-dispatch.json)

![Chromium 品牌第三阶段报价卡](stage-3-pending-card.png)
