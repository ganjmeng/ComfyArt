# #1184 已批准后停止生成的原生 Chromium 验收

精确提交 `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` 通过 1 项原生 Chromium 测试（5.81 s）。Git tree `db3f49a3ca1e2438ec91f9f0bd233275cd7c0654`，`dist` tree `74d0b8fd4e5b19d719248280999ebab5097191b7`。 [机器回执](EVIDENCE.json) [JUnit](browser.xml)

1. 在「生成前询问」模式下，从原生 Composer 发送插画请求，点击真实的批准按钮「运行」。浏览器收到 HTTP 202，服务端完成批准。夹具停在批准函数返回后、浏览器生成命令发送前。
2. 在同一对话点击原生 Composer 的「停止」，收到 HTTP 200。实际 Stop 处理器把当前轮次设为停止请求，MCP 和原付费守卫仍属于这同一个轮次。
3. 放行后，真实 MCP 返回 `isError: true` 和「当前对话轮次已停止，已拒绝提交，未扣费。」。聊天轮次记录为已中止。后端生成转发、浏览器付费命令、供应商报价、上传和提交均为 0，生成画布为空，付费守卫用量与提交表均为空。

本地通过真实聊天 API 建立询问模式，用确定性规划替身发出单条真实 MCP 请求，并传回真实拒绝文本。夹具只控制批准后的调度时机。测试使用实际 Stop 路由、Local 适配器的停止方法及原付费守卫。新增外部费用 $0。

![批准后，Composer 仍可停止，MCP 尚未交给浏览器](01-approved-stop-visible.png)

![停止后原生聊天显示实际付费守卫拒绝](02-stopped-native-refusal.png)

[复跑说明](fixture/README.md) [浏览器测试摘要](browser.log)
