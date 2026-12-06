# #1175 首次等待中 Stop

真实 Chromium 在原 WebSocket 仍连接时收到首张成品的等待。实际内置 Agent 通过应用的 loopback MCP 请求继续运行，用户调用 Stop 返回 200，最终助手状态为 aborted，错误为空，模拟供应商保留两次提交。 [状态摘要](stop-summary.json) · [精确复验 PR](https://github.com/ganjmeng/ComfyArt/pull/1176)
