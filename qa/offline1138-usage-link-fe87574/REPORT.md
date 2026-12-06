# #1138 与 #1156 本地 Usage 联合验收

本地候选 `fe87574a16dcd02151bc74118fd7eb66b86941a2`。第一父提交 `5c1552afaaed910171957c255cc7322f53a6867d`，第二父提交 `d019c13eef1d6232b635e0b1fea8e3dea8e8d439`。共同祖先 `82b8edb133fd4baf98c77f02cd97938a16837544`。候选树 `6c9de0eb8360fc779cf71460054dee529c1bdbcd`，打包树沿用第一父提交的 `b71839828cf2ca18b1b480c53ac42d7f19a06246`。

Git 只报告 `api/mcp_tools/_context.py` 和 `bot/mcp_image_run.py` 冲突。共同的 managed 图像生成路径用同一 paid reservation key 读取已登记的账务事件，套餐有批准行时直接取该批准行。分发时同时携带已批准静帧约束与可信服务端账务关联，工具结束时清理两者。常规图像沿用相同账务分发路径。前端仍只发送已有的生成命令和 holder 信息。内置生成分支保持原实现。

80 个本地定向用例通过，耗时 8.80 秒。关联静帧探针以真实本地 HTTP 路由经过套餐工具、已批准静帧分发、生成端点、提交回执及 Usage 查询。唯一一次替身供应商 POST 使用原 holder，重放不重复提交。SQLite 保留 0.04 美元估算及其关联的 0.03 美元供应商行，Usage 实际只展示关联后的 0.03 美元。金额和任务均来自本机替身，实付为零。

初轮 5 个 403 来自原 Usage 测试 fixture 未附带已有命令回执要求的 `client_id`、`project` 和 `action`。候选补这三项测试输入，保留全部作用域断言。两个父提交的 `git diff --check` 均通过。该候选未推送，未跑全量门禁。

- `linked-usage-receipt.json` 保留本机逐行账务、真实 HTTP 可见列表、holder 和提交次数。
- `linked_usage_replay.py` 是独立补充 pytest 探针，针对仓库既有 `bot_client` 与本地 Wavespeed fixture。本次通过临时 symlink 置于 `tests/test_local_linked_usage_replay.py` 执行，完成后已移除。
- `focused.log` 包含完整定向输出，`focused.xml` 为同次 JUnit。定向文件为 `test_usage_acp_link_1155.py`、`test_mcp_animated_package_1138.py`、`test_mcp_image_run_1155.py`、`test_acp_mcp_paid_1155.py`、`test_plan_quote_source_step_1138.py`、`test_dependent_quote_dispatch_1138.py` 及独立探针。
- `candidate-pins.txt` 固定本地父提交和树。 `merge-tree.txt` 保留自动合并冲突清单。 `SHA256SUMS` 核对证据文件。

精简比较分支已读回 `fe87574a16dcd02151bc74118fd7eb66b86941a2`。两处冲突独立复审通过。用量标识只留在服务端命令对象，生成派发结束后恢复上下文，保留原页面、项目、动作和 holder 校验。完整门禁此前通过的是父组合 `5c1552af`，本修订的全量门禁待验。 [比较代码](https://github.com/ganjmeng/ComfyArt/commit/fe87574a16dcd02151bc74118fd7eb66b86941a2) · [父组合原版完整门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47601179179/job/145929502881)
