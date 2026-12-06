# #1138 精简候选验收

候选代码 `8a6de8a4a4de3c490dd9bccad133cf88be4f63f9`，源码树 `746c2ffe7b5eb347dbfe4594de353e974cf9c080`，dist 树 `1662884d2ca5226de76dba32965965ef1cfbca48`。起点是主干 `9db9275`，仅整合 #1156、#1160 和动态海报差分。TypeScript 通过，两次 Vite 独立构建逐字节一致。

| 验证 | 结果 |
| --- | --- |
| 共享 ACP、MCP、报价、退款、计划恢复 | 443 通过，1 跳过 |
| 技能阵容、问询、预设与尺寸 | 105 通过 |
| Chromium 纯文桐灯 | 一次 Start、两次本机替身提交。1536×2048 静帧先落图，4 秒静音 3:4 循环将同一原图用作首尾帧。主产物计数 1 |
| Chromium 增加动效参考 | 只显示一条明确拒绝，零询价、报价卡和提交，Continue 返回 409 |
| Chromium 模型锁与落图回执 | 两条业务用例通过 |
| 原页面误回未请求的已付占位图 | 旧版实际 HTTP 回归两项失败。候选两项通过，错配返回 403，原等待继续。合法晚到回执仍只结算原轮次，重复不二次释放 |

| 一次整包确认 | 静帧与短循环落图 |
| --- | --- |
| ![模拟整包确认卡](full-one-quote.png) | ![两件合成交付落图](full-canvas.png) |

![不支持组合的单一原因](reference-refusal.png)

此轮右侧使用本机替身，真实费用为零。正式视觉、账务和签署仍待验收。 [冻结左侧](https://github.com/ganjmeng/ComfyArt/tree/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster) · [候选代码](https://github.com/ganjmeng/ComfyArt/commit/8a6de8a4a4de3c490dd9bccad133cf88be4f63f9) · [回执作用域回归](https://github.com/ganjmeng/ComfyArt/blob/8a6de8a4a4de3c490dd9bccad133cf88be4f63f9/tests/test_mcp.py)
