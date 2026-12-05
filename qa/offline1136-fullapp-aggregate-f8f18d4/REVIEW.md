# #1135 CRT 当前版与 #911 共享流程整合复验

在 #1136 原 PR `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e` 和本地整合 `f8f18d4933f54b117b50a3b4d241fa6823967989` 上，各使用一次真实 Chromium 走完固定 PULSE-84 brief。本机用脚本提供模型回答，供应商 HTTP 由本机模拟。两次的问询与报价截图逐字节相同，实际模拟请求记录除提交标识外也相同。真实供应商调用和费用均为零。

## CRT 同一 brief

一轮三题，涵盖磷光配色、界面信息模块和画幅，零预选并都可以自填。选择经典绿磷光、示波器及振荡器与 16 步音序器、4:3。脚本故意提出两条各 5 张的候选，页面只显示一条 1 积分的模拟报价。按 Start 前无生成 POST，真实本机 Start 返回 202 后只提交一次 Midjourney 模拟请求，带 `aspect_ratio=4:3`。MCP、模拟文件和画布皆为单张 2048×1536。页面正常收口。

| 证据 | 原 PR `e2bfeb6` | 本地整合 `f8f18d4` |
| --- | --- | --- |
| 问询 | [截图](crt-exact-question.png) | [截图](crt-integrated-question.png) |
| 报价 | [截图](crt-exact-quote.png) | [截图](crt-integrated-quote.png) |
| 校准图落入画布 | [截图](crt-exact-mock-canvas.png) | [截图](crt-integrated-mock-canvas.png) |
| 实际模拟请求及 Start | [原始记录](crt-exact-evidence.json) · [Chromium 日志](browser-exact-e2bfeb6.log) | [原始记录](crt-integrated-evidence.json) · [Chromium 日志](browser-combined.log) |

Lovart 冻结左侧同 brief 分两轮问询，余额 830→830→815。原图 PNG 头为 2048×1536，绿磷光画面上可见参考签名。ComfyArt 的 1 积分来自本机模拟报价。当前 CRT 真右图的画质、可读性、水印红线和真实扣费仍待验收。 [Lovart 第一轮问询](https://github.com/ganjmeng/ComfyArt/blob/88de026c92cc15485301fb2f87313ee72e460317/911/lovart-ai/crt-interface/03b-turn1-card-top.png) · [比例卡](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/06-turn2-ratio-card.png) · [画布](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/08-final-canvas.png) · [原图](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png) · [费用记录](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/notes.txt)

## 整合范围

三个父提交为共享流程 `fc27691f9b77b51bf95692f580e870a5bc6a7ef8`、PPT #1134 `d146b0dbbbc9ae87cce3e7a3fcc5eeeba3024797`、CRT #1136 `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e`。生产源码三方自动合并。手工合并双方重叠的七份测试断言和锁定摘要，并重新构建 `dist/`。复建字节一致。`api/auto_models.json`、ACP 和共享报价存储的相关入口保留聚合提交的原始字节。 [构成、文件与打包检查](composition.txt)

1,215 项定向测试通过，包括 CRT 与 PPT 共用报价时不同图片各占一条授权、视频保持既有路径、SQLite 恢复不重复扣减，且剩余获批图片仍可提交。组合提交另完成 AURA·K 同 brief Chromium，单次 16:9/2k 模拟请求，画布 2048×1152。 [定向日志](targeted.log) · [PPT 浏览器日志](browser-ppt-combined.log) · [PPT 模拟请求](ppt-integrated-evidence.json) · [PPT 问询](ppt-integrated-question.png) · [PPT 报价](ppt-integrated-quote.png) · [PPT 画布](ppt-integrated-mock-canvas.png) · [PPT 的 Lovart 冻结基线](https://github.com/ganjmeng/ComfyArt/tree/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual)

本地整合用于复验，原远程 PR 提交分别保留。签署、正式完整门禁和付费视觉验收继续按原卡执行。
