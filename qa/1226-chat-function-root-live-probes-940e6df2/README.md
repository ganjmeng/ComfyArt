# WaveSpeed GPT-4.1 mini 的 ask_user 兼容性

在 #1247 的 940e6df2 外部技能原生回放中，首个模型请求携带 56 个函数工具和 32,768 的输出上限，HTTP 400。该请求尚无裁片。认证目录与模型文档支持函数调用和图像输入。此处用六次小规模协议探针定位原因，统一使用合成文本与 64 个输出 token 的上限，返回的工具调用只作检查。[原始回执](https://github.com/ganjmeng/ComfyArt/tree/f36a5fd8/qa/1226-external-zip-artboard-inspection-940e6df2)

| 请求 | HTTP | 供应商回执 USD |
| --- | ---: | ---: |
| 无工具，合成文本，返回 READY | 200 | 0.0000072 |
| 仅原生 view_canvas，返回精确裁剪参数 | 200 | 0.0001504 |
| 完整 56 工具原始定义，复现初次回放错误 | 400 | 未报告 |
| 去掉整个 ask_user 后的 55 工具 | 200 | 0.0037932 |
| 单独保留原始 ask_user | 400，明确指出禁止顶层组合关键字 | 未报告 |
| 56 工具，只从 ask_user 的模型参数移除顶层 anyOf | 200 | 0.0039864 |

单独的 ask_user 返回 invalid_function_parameters，参数指向 tools[0].function.parameters。错误明示函数对象根不能有 oneOf、anyOf、allOf、enum、const 或 not。恢复的完整请求仅少了该顶层字段，其余结构逐项一致。保留 questions.items.anyOf、三个较长的工具描述及其他 55 个定义。正式路径仍由原生 bot_asks.validate_spec 执行参数验证。[对照总表](compatibility-receipt.json) · [原始失败](tool-full.json) · [唯一改动后的成功回执](tool-full-ask-root-removed.json)

4 笔成功请求的供应商回执合计 US$0.0079372。两笔 HTTP 400 无供应商用量，各保留为未知。全部请求的出站媒体数、实际执行工具数和生成供应商任务数均为 0。真实的双尺寸图像判断仍需在修复后用原生 Composer 回放。
