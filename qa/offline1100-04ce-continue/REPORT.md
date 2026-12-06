# #1100 Continue 的数量延续验收

精确候选 `04ce5e378c292b83d89046fe6e116a6cc8c29f0d`，整树 `ab9210688e5b7936803983d5a1495543e4b16386`，前端 `e3b98d45348a7b7222b320075bc2f4287c257f87`。Chrome 组操作真实 Continue 按钮及同聊天的新请求。HTTP 组使用实际 Bot 请求、SQLite、MCP 调度和供应商提交路由。LLM 和供应商为本机替身，零真实供应商调用与费用。兼容性修正后的此提交沿用 b019 的独立验证夹具，重跑同一组 4 项用例。

| 路径 | 实际观察 |
| --- | --- |
| 旧版 `78aaa65` | 真 HTTP 红证。同一原 run 已批准并提交一张后，从 Continue 再获一次报价批准，真实本机供应商收到第二条 POST。原快照中的硬额度 1 在调用中重置为普通 4。 [旧回执](before-78aaa65/results.log) |
| 当前 UI 续跑 | 测试用步骤预算让首张 16:9 方向板已提交的原 run 正常暂停。按钮 Continue 返回同一 run ID。原样重放及附带冲突 `text`、`goal_text` 的请求都保留原始目标和额度 1。三次续跑均无追加价格请求、报价卡、生成命令、供应商上传或提交。 [初始暂停](chromium/04-original-paused.png) · [额度提示](chromium/05-continue-exhausted.png) · [完整请求](chromium/evidence.json) |
| 同一聊天的真实新请求 | 浏览器向同一 chat 的 `/send` 提交「新任务。总共一张图。请做一张全新的正方形频道头像。」应用建立不同 run ID。用户单独确认后输出一张实际下载的 2048×2048 本机替身头像，原 run 与新 run 的计费事件各一条。 [新报价](chromium/06-new-request-quote.png) · [新画布](chromium/07-fresh-output.png) · [头像替身 PNG](chromium/mock-artifact-2.png) |
| 成功与回执丢失 | 正常提交以及本机供应商 POST 成功、浏览器回执丢失两例，原 run 后续各维持一次价格请求、一次提交。丢回执的账务状态保持 `unknown`。 [正常](http/spent.json) · [丢回执](http/unknown.json) |
| 明确退款 | 本机回执明确退款后，原 Usage 变为 `void`。同一 run 继续，补报一次并提交一个替补任务。模型再次尝试一个新报价时，两次计价和两次提交均保持，表示退款只释放一单位。 [退款与替补回执](http/refunded.json) |

当前额度提示说明本次未提交。截图仍可见通用重试按钮，初始暂停文案可以显示已提交输出待回收。重复恢复实际返回同一运行，额度占用保持。旧右侧对话和新需求的图片都是本机替身。Lovart 历史同 brief 三板和待选方向保持原归档，本轮没有付费重跑。 [Lovart 冻结停点](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png)

## 重放

使用项目测试依赖、Playwright、Chromium 与 C 编译器。复用已核对同一 package-lock 的依赖目录可运行隔离 worktree。脚本验证精确提交、限制到本机回环并输出 JUnit 和请求记录。选择 `chromium` 或 `http`，每次使用不同的全新结果目录。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./reproduce.sh /path/to/ComfyArt /path/to/new-results chromium
```

[机器摘要](SUMMARY.json) · [校验清单](SHA256SUMS)

`b01929f` 的完整门禁发现两处兼容问题。该候选会访问旧定向上下文没有的字段，而且叠加 #1160 时传入的报价结果参数已改名。`04ce5e3` 保留额度拒绝的可见反馈，使用公用调用方式，并通过 28 项正式源和 31 项同产物对照的定向回归。 [前版完整门禁](../hosted1100-b01929f/REPORT.md) · [正式源 JUnit](04ce5e3-exact-focused.xml) · [对照 JUnit](04ce5e3-combo-focused.xml)
