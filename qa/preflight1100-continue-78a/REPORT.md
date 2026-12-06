# #1100 Continue 续跑总量审查

提交 `78aaa65fe58c47f4094409b9fd74682a6b6d1274`，树 `dbae1797df97fc89c6035a7d9e66b486c9af86f2`。源码和打包产物保持原样。

## 真实回环 HTTP

独立复跑使用真实 HTTP Continue、SQLite run 和租约、原报价与计费检查点及 MCP 守卫。供应商由本机回环替身接收请求，实际外部支出为零。原文「总共一张图」的首次确认后，服务端记录上限 1 与一条已完成付费事件。继续同一个 run 后，实时守卫恢复成默认上限 4，新的确认后发生第二条替身提交。两条 Usage 均为 `done`。

本次测试保留当前缺陷的实际行为，测试通过代表成功复现。[HTTP 复现记录](http-results.log) · [JUnit](http-results.xml) · [重放脚本](replay-http.sh)

## 初次进程内复现

使用真实 SQLite run、租约、检查点、Continue 路由处理器、共用调度器和 MCP paid guard。调度边界和供应商响应采用本机内存替身，socket 连接全部禁用。环回 HTTP 测试在创建 AF_INET socket 时被环境拒绝，因此未验证实际 HTTP 客户端或供应商传输。现有 #1096 测试提供了这部分的重跑支架。

1. 用户原文为 `总共一张图。`。初次批准一行，提交一次；检查点记录已完成任务、已用报价单位 1 和该报价行剩余 0。
2. Continue 路由返回同一个 run ID，传入空的 `text` 和 `provider_text`。按 `_run_turn` 的实际入口调用 `paid_guard.begin_turn` 后，guard 从严格整轮上限 1 变为普通上限 4，已用为 0。
3. 按运行时实现恢复同一 run 的原始目标、已付调用、已批报价行、计数、预算和计划作用域。新的独立报价经批准后仍到达第二次 MCP mock 提交。SQLite 中该 run 有两个 `done` 的 `paid_call` 事件。

可复演资料为 `test_continue_quantity_no_socket.py` 和 `no-socket-78aaa65.log`。其后按相同精确提交进行了上面的真实 HTTP 复验。

## 可复用的持久状态

- `bot/agent_loop.py` 的 `RunContext.state()` 保存 `paid`、`count_table_sent`、`quote_submit_charge`、`confirmed_image_rows` 和计划作用域。原始 `goal` 独立保存在服务器 run 记录。
- `paid_gate` 用 `pending_paid()` 将待确认的计费记录及检查点在同一 SQLite 事务中写入。调用与已有 paid key 关联。`paid_done()` 保存状态、任务和产物 ID，`paid_void()` 保存已退款 ID，并以同一计费事件更新退款状态。终态 Usage 更新和后续 checkpoint 当前使用独立事务。
- 旧数据可以证明某些已成功单件调用的消费与退款。计费事件记录金额和产物，缺少每次批准或提交的精确单位。`count_table_sent` 是按报价累计的图像尝试，报价行只表示当前批准。未知回执和多件调用需要精确的保留单位，累计次数、产物数量和金额都不足以普遍还原它。

## 最小后续设计

- 新 run 在付款前从用户原始目标保存明确整轮数量。Continue 在通过同一 run、项目及所有者的租约后恢复上限和已占用单位。不从新的模型计划名或可编辑的聊天显示块恢复授权。
- 在共用 paid admission 用已有 paid key 原子预留 `gen_units(name, prepared_args)`，与待确认的现有计费记录一起持久化。对同一次调用只有一个预留。对保留中的调用跳过重复扣减，在实际 MCP 入口校验这条预留。防止实时 guard 将同一个已有预留再扣一次。
- 一次提交成功、等待确认或账务未知均占用额度。确定未提交或经验证的同一任务退款才释放相应单位。沿用已有任务关联和 `voided` 幂等键。为旧的严格限量 run 仅用可验证证据恢复，多件或未知消费无法精确恢复时保留占用，允许检查和对账。
- 在显示下一张报价卡前校验剩余额度，并在提交前复检。覆盖同一 run 恢复后第 2 次提交被阻止、退款后可补 1 件、多件或部分退款、未知账务、幂等重放，以及普通分段确认和真正的新用户任务。
