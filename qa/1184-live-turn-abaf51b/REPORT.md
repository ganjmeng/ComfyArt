# #1184 原生 Stop 与迟到请求验证

正式 Draft `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` 保持主干前端产物。内置 MCP 地址绑定当前助手消息，已结束的旧地址不能消耗新一轮额度。批准返回后和浏览器提交前都核对当前同一轮的 Stop。已接收的任务仍返回已有回执，其用量和包装阶段留在原轮次。

核心 72 项、相邻 193 项通过。中英文两条原生 UI Stop 用例均在审批返回后观察到零浏览器提交与零计费单位，已接收任务的两项回执对照也通过。全程仅本机替身。 [核心测试](ui-stop-core.log) · [相邻测试](ui-stop-adj.log) · [原问题 #1183](https://github.com/ganjmeng/ComfyArt/issues/1183) · [Draft #1184](https://github.com/ganjmeng/ComfyArt/pull/1184)

横幅叠加验证 `0c8ca9d0` 保持 #1110 前端树，定向 147/147，原生 Stop 与回执定向 4/4。包装叠加验证 `980eaa3d` 保持 #1111 前端树，214/214。 [横幅测试](../1110-live-turn-overlay-0c8ca9d/ui-stop-focus.log) · [包装测试](../1111-live-turn-overlay-980eaa3/stop-focused.log)
