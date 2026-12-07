# 共享具名参考图编辑与精确尺寸

主干候选 `da4354dcede224f3cf259ef8d8131fe224c33309`，父提交 `9db927553255a86a232e4efd698da977db7cac9e`，前端 dist 指纹 `74d0b8fd`。木语工坊 Draft 上的并行验证候选 `a83c6eb0b864d139f5c7b2d795b6836da7feb331`，父提交 `649c5773c75cde94c3f22bdfc01a96ad95278f38`，前端 dist 指纹 `a64edaa3`。只调整通用 MCP 选择逻辑和测试，既有打包与人像的冻结尺寸模块指纹也通过。主干候选的共享路由、旧尺寸和包装校验共 277 项定向通过。 [JUnit](legacy-pins-after.xml)

具名编辑模型同时绑定参考图语义、尺寸、原生报价和实际执行。型号与给定尺寸或参考图不兼容时在生成前拒绝。回环验证 Seedream v4.5 Edit 的参数为 `size=2048*2048`，只有一张内容参考。用木语工坊已验收的真实 JPEG 导入，文件、画布下载和供应商替身唯一 multipart 上传逐字节匹配。Start 分支一次确认，Cancel 分支零上传、零任务。派生 Before 为合成回归产物。实际外部费用均为零。 [接受回执](source-start/evidence.json) · [取消回执](source-cancel/evidence.json) · [通过双审的 After](../1092-kigu-after-clean-scene-649c5773/README.md)

![已通过审图的 JPEG 和 Seedream Edit 原生回环报价](source-cancel/02-quote-1.png)

![取消后原生画布保留同一 JPEG](source-cancel/03-cancel-kept-only-after.png)

正式 Before 取消探测复现了本机归档 schema 与供应商当前目录的差异。官方 Seedream v4.5 Edit 的自由尺寸字段标有 `x-hidden:true`，应用当时只对已验证的 Qwen 适配该字段，故在发出正式价格前拒绝。供应商账本只有目录及余额读取，价格、上传、生成均为零。该轮浏览器等待报价后测试退出，保留失败记录和精确目录片段。 [官方目录差异](official-block/selected-catalog-schema.json) · [停止回执](official-block/evidence.json) · [完整定向结果](unit-fenced-v2.xml) · [补充定向](additional-gates-fenced-v2.xml)
