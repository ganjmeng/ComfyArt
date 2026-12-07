# #1198 普通参考图编辑的报价模型绑定

用同一冻结原照在普通 Agent 打开一行 3:4、4K、单参考报价。真实 Chromium 走原生 Start、真实 Local Agent 和 MCP，并用回环供应商返回已经购买的历史全身 PNG。原始照及回放原件的 SHA-256 与归档一致。这里验证模型、价款、审批和交付链路，所有运行均无外部供应商请求、无新增费用。 [原实付与尺寸](../1108-paid-full-capture-5eb2cd61/REPORT.md) · [需求 #1198](https://github.com/ganjmeng/ComfyArt/issues/1198)

| 原版显示 Sunburst，回环服务收到 Seedream | 修复后报价、浏览器与供应商同为 Sunburst |
| --- | --- |
| ![修复前的原生费用确认](red/01-approved-sunburst-quote.png) | ![修复后同一模型的费用确认](green/01-approved-sunburst-quote.png) |

![既有付费原件从回环服务重新落图](green/02-historical-full-capture-placed.png)

- 修复前 d431f91c 配置隔离编辑默认 Sunburst，原生确认 18 积分，随后浏览器路径提交 Seedream。测试 oracle 按不同模型显式失败，回环已有一次原照上传，未交付。
- 修复后 d6170daf 三个正向回放分别覆盖同一隔离默认、普通默认配置下显式编辑模型、模型仅写在报价行顶层。每次原生确认 202、一个同源引用上传、一次 Sunburst 4K 提交、同 SHA 的 2480×3312 PNG 落板和 Done。正式画布回执来自既有付费原件。
- 修复后会重用已确认行里的模型和单图价款。普通内容、风格、构图引用和底图共用同一代码路径；结构参考、其他技能专用审批与既有备用模型确认仍在各自路径。旧记录缺少绑定需重新报价，仍可查询已接收任务。报价模型变动或价格超出批准金额时，使用既有一次性提交凭证拦截。

模型偏好在报价后禁用 Sunburst，本机没有发起生成。模拟实时价格从 US$0.1755 涨到 US$0.20，实际运行入口返回 HTTP 409。两次均保持同一次 Start 后的拒绝，素材上传和供应商生成提交均为 0，界面提示重新报价。 [禁用回执](unavailable/receipt.json) · [涨价回执](price-rise/receipt.json)

![报价后禁用模型时的零提交](unavailable/03-approved_model_changed.png)

定向回环与本地测试共 523 通过，原生 Chromium 五个场景通过。浏览器夹具由同一共享回环设施运行，具体版本、模型和零提交证明见回执。 [修复前](red/receipt.json) · [同条件复测](green/receipt.json) · [普通配置](stock/receipt.json) · [顶层模型字段](top-level/receipt.json) · [运行入口](fixture/run.sh)
