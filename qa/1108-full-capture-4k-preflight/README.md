# #31 全身原片的 4K 报价核对

普通 Agent 的同源棚拍实验使用 3:4、4K、一张内容参考，并经原生单行报价。为了隔离取景方式，测试环境把编辑默认模型设为前两次实付使用的 Sunburst，产品源码和实际默认配置未改。以下两次未产生媒体提交或供应商任务，均保留了真实报价和请求回执。

| 第一轮显示 78 积分 | 明确按默认 medium 后显示 18 积分 |
| --- | --- |
| ![max 报价卡](first/quote-card.png) | ![medium 报价卡](medium/quote-card.png) |

- 第一轮报价计划传入 quality max，退回后的运行参数省略 quality。供应商分别返回 US$0.7785 和 US$0.1755。夹具在生成前撤回媒体授权，供应商记录只有参考上传。原生签收卡复用了报价和确认流程，生成流水为空。 [规划、报价与订单记录](first/evidence.json) · [供应商记录](first/provider-requests.jsonl)
- 第二轮确认了一张 US$0.1755 的 Sunburst 报价。运行请求尝试转向 Seedream，由夹具拦截，终态自检为 1/0/0/1。该拒绝发生在本机测试边界。 [落板自检与拦截](medium/evidence.json) · [供应商记录](medium/provider-requests.jsonl)

全身原片和裁切在证据齐全后单独记录。这两轮只验证出报价与运行可能不一致，不能作为当前全身成片或视觉通过记录。 [回执](receipt.json) · [历史真图](../1108-paid-single-three-quarter/REPORT.md)
