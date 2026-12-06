# #31 三张实付人像与 Lovart 原件

固定 3cecf08612bbed2d7a8e3ef7e04a49a651e4886f，前端 508713e5b89c756c2f0f7c47bae4db78352d610e。原始人物照、原简报和 A/A/A 不变。一次真实 Start、三个真实 WaveSpeed 任务、三张落板，自检 3/3。每张原件与画布 SHA-256 一致。规格是实际供应商 3:4／2K 档的 1664×2224。此次媒体 US$0.310500，DeepSeek US$0.059213，合计 US$0.369713。 [账务、原件、任务和画布回执](receipt.json)

| 景别 | Lovart 冻结真图 | ComfyArt 本轮真图 |
| --- | --- | --- |
| 头肩特写 | ![Lovart 头肩特写](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-03.png) | ![ComfyArt 头肩特写](closeup-original.png) |
| 半身 | ![Lovart 半身](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-01.png) | ![ComfyArt 半身](half-original.png) |
| 七分身 | ![Lovart 七分身](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-02.png) | ![ComfyArt 七分身交付](three_quarter-original.png) |

两位独立审图者确认头肩与半身景别清楚，黑白叠穿、卡其裤、黑发和自然肤质保留。最远一张已收进膝线附近、无露鞋，仍偏紧，未确认达到约定的小腿中部。半身漏了心形吊坠，半身和最远一张都没有原照的袋带和橄榄色挎包。右侧灰棚景更冷，三张目光方向更接近。完整视觉验收仍待通过。

前两次正式调用分别拦截了互相矛盾的景别描述、以及原预览漏附的五条执行参数。第一轮无确认，第二轮有确认和三次获准原图上传，均无外部生成任务和 WaveSpeed 扣款。两轮 DeepSeek 共 US$0.015420120。最终在共用 quote_plan 预检要求同一描述，并让报价与执行渲染同一个已确认人像方案。520 项定向回归、前端构建、真实浏览器与批准及取消的离线回放均通过。

![三张真实成品在当前画布](03-canvas.png)

[并排审图合页](role-comparison.jpg) · [当前原生报价](02-three-shot-quote.png) · [同源复跑](replay.md) · [前一次预发拦截账务](prior-submission-fence.json)
