# #1213 · 显式要求先报价的单项任务

固定原生对照使用 #1213 的同一条 1:1 稚拙手绘插画简报，在技能表单选择黑白线稿。默认确认阈值为 50 积分，单项价格由本地回环提供，等于 10 积分。计划器执行固定工具脚本，原生 Composer、`quote_plan`、价格卡与取消通过真实 Chromium、后端和共享 Agent 循环运行。没有外部模型请求或花费。 [原生回执](native/evidence.json)

修复前，固定 `9db92755` 在低于阈值时返回 `start:true`。用户已明确要求先看价格，仍无法从原生卡取消。修复后，共享 `quote_plan` 的布尔字段 `require_confirmation:true` 要求先显示原生卡并等待确认，单个步骤也适用。确认卡只授权列出的调用，过期时沿用现有重询，恢复时继续按同一已确认报价判断。省略字段或传入 `false` 保留原阈值行为。仅含免费工具的报价不会授权同批次里另一个付费工具。 [修复前定向复现](red.log)

![默认 50 积分时，原生确认卡等待用户确认这条 10 积分报价](native/02-stock-50-credit-native-canvas.png)

![取消后的原生画布仍为空](native/03-cancelled-with-empty-canvas.png)

正式候选 `29f8d4340bae224355ae14cdd70702c52ab0653c` 直接基于 `9db927553255a86a232e4efd698da977db7cac9e`，前端 Dist 树 `74d0b8fd4e5b19d719248280999ebab5097191b7`。浏览器取消返回 HTTP 202，回合结束原因为 `user_stop:quote_declined`，画布无生成图，供应商媒体上传与生成提交均为零。定向及相邻回归 118 项全部通过。既有浏览器样式测试使用本机 Chromium 与回环静态服务。独立 Chromium 回放连续两次通过。 [定向回归](focused.xml) · [独立 Chromium 回放](native/browser.xml)

## 重放

在 Linux 使用已安装项目测试依赖的 Python 3.12、Chromium 和 C 编译器。运行器核对候选、整树和已提交的 Dist，通过回环地址提供固定价格。

```sh
POSTER_PYTHON=/path/to/test-env/bin/python \
POSTER_CHROMIUM=/path/to/chromium \
./fixture/replay.sh /path/to/ComfyArt /path/to/new-output
```
