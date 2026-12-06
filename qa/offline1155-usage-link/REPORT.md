# #1155 管理式 ACP 图片的用量估价

基线 `82b8edb133fd4baf98c77f02cd97938a16837544` 与修订 `d019c13eef1d6232b635e0b1fea8e3dea8e8d439` 的 dist 树同为 `143131059e869dd01577b7c86a2020e7967c7124`。这次仅更新 Python 账本关联与 Usage 投影，包含一次性批准命令和既有持久事件，沿用同一 UI 构建。

| 真实 Chromium 流程 | 基线 | 修订 |
| --- | --- | --- |
| 按 US$0.04 模拟准入，刷新至 US$0.03，浏览器正常回执 | US$0.03 与 US$0.04 两行 | 仅 US$0.03 提交估价 |
| 供应商替身先接受，任务号晚于本地超时 | US$0.03 和一条未知 | 仅一条扣费情况未知 |

两种流程各发出一次本机模拟供应商 POST。正常流保留两条持久账目，预计花费显示与分页按同一任务关联。晚回执流保留原运行的未知状态和服务商提交估价两条原始记录。Usage 可选显示未知时只返回一条空金额。真实供应商费用始终为 US$0。截图中的 US$12.34 余额是替身值。 [基线 JUnit](82b8edb/browser.xml) · [修订 JUnit](d019c13/browser.xml) · [可执行重放](replay/README.md)

| 同一模拟任务，基线 | 同一模拟任务，修订 |
| --- | --- |
| ![基线同一任务两条估价](82b8edb/settled.png) | ![修订后同一任务一条提交估价](d019c13/settled.png) |
| ![基线晚回执新增估价](82b8edb/late-reply.png) | ![修订后晚回执只显示一条未知](d019c13/late-reply.png) |

显式关联由服务端已持久化的准入事件和已接受的供应商任务建成。日志、模型、同价和时间不用于匹配。关联只影响 Usage 列表，保留账本用于预算、恢复和审计。无可信关联的历史、普通 Studio、不同任务与所有者保持各自记录，关联写入失败时供应商行仍可见。精确零价不回退到非零准入估价。只发生本地预算释放时，已接受供应商任务的估价仍可见。56 项邻接定向测试通过，独立复验覆盖晚回执与本地预算释放。 [原版定向红灯](usage-final-82b-red.log) · [修订定向](usage-final-green.log)

同一提交另通过 134 项真实 ACP 子进程、恢复与预算回归，覆盖 Hermes 与 DeepSeek Harness。前端产物和正式 PR 的 Draft 状态已复核，标准 Actions 成功。 [恢复和预算](usage-acp-recovery.log) · [标准 Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47603299011)

独立扩大回归 316 项通过，覆盖 MCP、ACP 子进程、Agent 预算、模型和价格授权、WaveSpeed 以及 Usage。 [原始邻接套件结果](d019-adjacent.log) · [JUnit](d019-adjacent.xml)
