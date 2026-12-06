# #1100 · 选板绑定前置检查

## 校验结果

用同一个 Playwright 输入重跑干净的 78a，源码树 `dbae1797df97fc89c6035a7d9e66b486c9af86f2` 和打包树 `e3b98d45348a7b7222b320075bc2f4287c257f87` 无变化。两次真实浏览器 HTTP 均选 `B`。只切换模拟模型最终报价及提交的引用来源。`first` 使用 A，上传 A 的 21,703 字节，选板断言预期失败。`selected` 使用 B，上传 B 的 21,792 字节，正常通过。提取器重新读取每次下载的原件并核对 SHA-256 与字节数。每次各有四次 mock POST，真实费用为零。[已发布的 93f 反例](https://github.com/ganjmeng/ComfyArt/blob/ecc63cd2b23bbbfb372d90a90e10651bc4bf2e8e/qa/preflight1100-prequote-93f/REPORT.md) · [78a 反例日志](paired-78a-first/browser.log) · [78a 正常日志](paired-78a-selected/browser.log) · [提取结果](chromium-ab.json)

78aaa65 的真实 SQLite 证实，过期的原 lease 在别的 lease 尚未取得时仍可通过 `save_checkpoint` 写入。换成新的 lease 后，原写入被拒。218d965 合并体的 `_settle_image_receipt` 用服务端已接受的 task 和 holder 核对浏览器，正常工具结果仅保留 holder 等普通字段。合并体的 `JobResult` 落图也没有 task ID，而且 `_PlanGate.record_placement` 仅收同报价 `source_step` 对应的前置行。[SQLite 探针](prereq-78aaa65.log) · [回执探针](prereq-218d965.log)

## 实现切口

| 顺序 | 文件 | 最小责任 |
| --- | --- | --- |
| 1 | `api/mcp_commands.py`、`api/mcp_tools/canvas.py`、`src/jobs.ts`、`src/botCommands.ts` | 承接 #1156 受管提交和 #1138 受管等待。在服务器接受回执时由当前 paid row 的内部 sink 记实际 task+holder，普通工具结果照旧。落图时在 `JobResult` 记录实际完成的 task，关联同一受保护等待的 holder 与 `{shape,asset,kind,src}`。精确匹配任务、行、画布和落图。原有 `isCurrentPlacedOutput` 支撑重新核实。 |
| 2 | `bot/skill_output.py`、共享 `bot/generated_choice.py`、`bot/agent_loop.py` | 已选技能的声明启用共享工作流。在一次显式批准的生成批次中，按已批准行建立有序候选。选项的标签可用审批文本，权限只取 row→task→holder→placement。保留同一版 `generated_choice` 持久字段供下一报价及 Continue 读取。候选数量跟随批准行。单板用「采用这张」与「返回修改」共用现有两选项卡，返回修改不授予选板。 |
| 3 | `api/mcp_tools/bot_tools.py`、`api/bot.py`、`api/run_store_sqlite.py` | 复用 `_await_ask` 与答卡 HTTP。仅由 Local run owner 注册服务器构造的卡和冻结映射。答复先写带版本的 checkpoint，校验 owner、workspace、chat、project、run、ask 及来源批次。写入需原 pending ask、当前 lease 与 `lease_expires_at > now`。提交成功后更新 live RunContext，再销毁 PendingAsk 并唤醒等待者。重启时已确认 B 继续有效，未答旧卡作废，在已保存候选上重开新 ask。结果消息块可从 run 投影。 |
| 4 | `bot/local_llm.py`、`api/mcp.py`、`api/mcp_tools/canvas.py`、`src/botCommands.ts` | 共享校验在显式和隐式报价进入路由/询价前运行，最终工具提交在授权扣占和创建 holder 前复检。固定从服务端映射选中的 `content` 图形；其它已授权用户附件沿原规则。通过项目作用域内受保护的只读命令核对活画布图形和资源，最后上传使用同一资源。若项目存储允许原路径替换字节，附服务端输出摘要并在读取上传源时核对。用户必须另行批准第二张报价。 |

首段先复用 Local owner 走完整真实路径。托管 ACP 将来调用同一服务，共用受管 MCP 命令和恢复租约。现有 `ImageSubmission.active()` 与 `_ReceiptOrigin` 用于绑定浏览器，请求用户、项目、run 及内部调用权限也须在进入受保护流程时一致。旧的 `/get_canvas`、聊天消息、Ask 可见选项链接和 LLM 工具返回均不作为授权。待答期限只作用于这张卡，已答的同源资产在 Continue 时重新核验。`confirmed_image_rows`、次数、退款、pending/unknown 和重复提交由现有授权及数量逻辑处理，本改动只返回已选来源或阻止当前调用。

建议共享服务的接口只暴露四个动作。`record_producer_receipt(scope, quote_id, row_key, accepted, placed)` 接收已核实的两段回执。`open_generated_choice(scope, quote_id, ask_id, expires_at)` 从已落地的整批行构造弹出的卡并固化映射。`answer_generated_choice(scope, ask_id, option_id, now)` 按同一 run 和 lease 持久化用户选择。`verify_selected_source(scope, refs, ref_modes)` 给报价和最终提交返回同一可信来源或本地拒绝。`scope` 由当前运行所有者构造，带 owner、workspace、project、chat、run 与 lease。报价遇到错误引用可让模型重提，避免改变用户已经选择的来源。受保护单选如果同时收到顶层 `selected` 和嵌套 `answers`，需使两层表示同一合法选项。两轮普通多问题 Ask 的通用答案规则保持沿用。[普通多问题回放测试](test_receipt_prerequisites.py)

## 下一次验证

1. 沿用 #1099 实际 Chromium 固定 brief。选 B 后报价与生成均用 A，应在额外询价、卡、上传及供应商 POST 之前拒绝。随后更正为 B，验证一份独立新 Start 与 B 原件 SHA。原有批准后换 A 必须持续拦截。
2. 通过实际 owner 和受保护命令检查迟到或重复答复、其他 chat/project、旧 lease、取消、候选丢失或资源已换。等待回执晚于下一张卡时，只能归属于原任务行。对于只临时修改画布的验证，保持原图的正常公开下载。
3. 在选择并持久化后、第二次报价之前暂停，通过现有 `/runs/{rid}/continue` 获得新 lease 后只允许 B。保留原来未消费的独立确认逻辑。在成功提交后的恢复控制组确认四个原 holder 及四次 mock POST，并对未提交的过期选择要求重新打开卡。

## 复演

执行 `bash reproduce.sh <78aaa65 的干净 ComfyArt checkout> <218d965 的干净 ComfyArt checkout>` 运行两个 Python 前置探针和普通问询控制。`extract_ab_evidence.py` 依序接收 93f 反例、78a 正常对照、78a 反例的 `evidence.json`。同目录保留各自的 `mock-artifact-*.png`。

对 78a 重跑时，将本包 `playwright/replay.sh` 依序传入干净 checkout、源码 `78aaa65fe58c47f4094409b9fd74682a6b6d1274`、树 `dbae1797df97fc89c6035a7d9e66b486c9af86f2`、打包树 `e3b98d45348a7b7222b320075bc2f4287c257f87`、新的结果目录、`cover-implicit-count`，以及最后一个参数 `first` 或 `selected`。`POSTER_PYTHON` 应指向含 pytest 等项目测试依赖的解释器，`POSTER_EXTRA_PYTHONPATH` 可指向 Playwright 模块，`POSTER_CHROMIUM` 指向 Chromium。脚本启动前清空环境，出站限制到环回。两组只切换本机模型替身采用的引用。[成对复演脚本](playwright/replay.sh)
