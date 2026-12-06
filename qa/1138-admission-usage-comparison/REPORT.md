# #45 原生 Usage 回放与准入关联

同一份冻结桐灯会话和实际历史供应商 PNG、MP4 通过本机 Chromium 回放。三个候选使用同一前端树 `3259d5a6b25cfadc54d7632549410a2459cc5aee`。每次均观察到一个原生 Start、静帧和视频各一次本机生成请求，以及一次静帧上传。金额来自本机替身的会计记录。 [固定版本、素材和回执指纹](COMPARISON.json)

| 候选 | Usage | 数据库事件关联 | Chromium 结果 |
| --- | --- | --- | --- |
| `ee2e26e15d2fa593bb6a7c3ee9dbb6d267ee723f` | 4 行，共 US$2.772 | 表存在，0 条关联 | 交付完成，Usage 断言失败 |
| `e7f39279f682151672bc3acb23c449efbbe9093f` | 2 行，共 US$1.386 | 1→2 静帧，3→4 动效 | 2 项通过，13.98 秒 |
| `0e1b490f20d53bd2013f84d0def14799849d2408` | 2 行，共 US$1.386 | 1→2 静帧，3→4 动效 | 已归档原生回归通过 |

![ee2e26e1 的 Usage 仍显示四行](ee2e26e1/usage-visible.png)

![e7f39279 的原生 Usage 只显示两条供应商记录](e7f39279/usage-visible.png)

`e7f39279` 是本次观察到第一版能将已持久化的准入事件送过内置 Local MCP 边界的候选。现有 `paid_gate` 以已获批的行保存准入事件。内置 MCP 派发前验证同一活跃 turn、项目和 pending reservation，接收端检查一次性回执与调用工具和参数一致后，才设置使用量关联上下文。已有浏览器任务转发和供应商计量分别关联 `generate_image` 到 `ws:offline-still-1`、`animate_image` 到 `ws:offline-motion-1`。原始四条事件仍在账本，已关联两个逻辑行在 Usage 视图投影时隐藏。后续提交的掉线、供应商回执不确定等行为超出本次正常交付回放。

原始 PNG SHA-256 `994283b32545e44edf934cf989d0baf7e74bc5b8d3e5c60a06db7272a39da1e6`，静帧落图与视频输入 `75b8555ade578f4fda2aa088cf9d530f201e50ec6acebfe0cb16d40a43ea881e`，原始及画布视频 `64c19896216fbc9886b5fc6323f41827b13c7eb36be22faa9751c06ee2dad3d8`。 [原生报价](e7f39279/one-quote.png) · [最终画布](e7f39279/live-canvas.png) · [ee2e26e1 日志](ee2e26e1/browser.log) · [e7f39279 日志](e7f39279/browser.log) · [0e1b490f 日志](0e1b490f/browser.log)
