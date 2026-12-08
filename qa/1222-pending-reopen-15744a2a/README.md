# #1222 结果待确认后重开项目与恢复对话

精确候选 `15744a2a` 使用真实 Chromium 与本机供应商替身。用户在 Meta 广告技能中选择 Feed 4:5，确认以 75 积分制作 2048×1152 的第 2 阶段方向板。供应商 HTTP 200 空任务 ID 与 HTTP 503 空任务 ID 分开回放。每种情况均有一次模拟提交、零轮询、一条待确认诊断，费用为 US$0。

![回执未带任务编号，原生画布保留待确认框](chromium/03-before-reopen-pending.jpg)

画布自动保存后重载同一项目，再从「历史对话」打开原会话。原待确认形状 ID 保留，历史恢复时没有可继续按钮。直接调用中英文 Continue 路由均为 HTTP 409 `paid_unconfirmed`。SQLite 保存的收据不变，额外模型调用、MCP 调用和供应商 POST 都为零。[五例回执与汇总](verification.json)

![重开项目并打开原会话后的待确认卡](chromium/04-reopened-pending.jpg)

## 复跑

依赖需要支持 Chromium 和本机回环。使用 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH`、`COMFYART_QA_CHROMIUM` 指定本机工具。本目录含随夹具一起展开的冻结简报，文件 SHA-256 见汇总。回放先检查项目持久化存储，确认占位已落盘，再执行重开。

```bash
bash replay.sh /path/to/checkout 15744a2a2fbe32e00062b8517a9ed82fb1bd1f2e /path/to/new-output
```
