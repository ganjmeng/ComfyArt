# #1207 同树续租与 S8 停止边界复核

正式 Draft #1207 的 `3a62f271` 与 105 秒续租回放候选 `e436dda8` 共享同一 parent `9db92755`、源码树 `04a83bbd` 和 dist `74d0b8fd`。两个提交逐文件无差异。#1207 改动只有共享 `RunContext.heartbeat_s` 的策略读取和对应长等待单测。普通回环中，两个语言的 Claude Code S8 均通过，心跳函数调用为零。内置 Agent 的长等待测试调用了实际心跳函数，租约和结束状态均通过。 [正式 Draft](https://github.com/ganjmeng/ComfyArt/pull/1207) · [同树候选托管回执](https://github.com/ganjmeng/ComfyArt/actions/runs/47977301473)

| 复验 | 仅续租 `3a62f271` | 续租与 #1184 组合 `34de1ae7` |
| --- | --- | --- |
| 普通双语 S8、内置长租、MCP 和外部 Agent 相邻回归 | 20 通过 | 26 通过 |
| 按照既有回环夹具固定停止边界顺序 | 中英均观察到第五条模拟提交，两个期望四条的断言失败 | 中英均通过，保留四条，迟到操作被拒绝 |
| 被动观测 S8 的心跳函数调用 | 中 0、英 0 | 中 0、英 0 |

已重新核验正式头官方作业的原始 ZIP，317134 字节、SHA-256 `85305b93a5d4f12d924d99d31c5640be5a980033af6fa0632b5103c21f967030`、ZIP CRC 通过。中文 S8 报五次模拟提交且记录四条的原上限已经触发。托管日志缺完整请求调度证据。受控本机复验独立证实停止边界的共享代码缺口，观察与托管记录相容。 [正式头官方作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47823543085/job/146643878307) · [#1184 受控回放](https://github.com/ganjmeng/ComfyArt/pull/1184)

现有 #1184 修复负责回合边界，#1207 修复负责内置 Agent 续租。接入依赖为 `abaf51b3` 原有提交；该修复同一个回合身份贯穿 MCP 与生成提交，需整体保留。作为验证候选使用已存在的 `34de1ae7`，附加三条主干门禁修复的同产物对照 `1f1eb618` 官方完整门禁退出 0。正式分支均保持原样，待角色签收后由既定合入流程推进。测试使用本机回环，新增供应商费用 US$0。 [既有组合门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47827440710)

初次本机相邻用例的观测夹具提前退出，复跑时已修正该装配，原产品断言保持原样。本目录提供 [机器回执](receipt.json)、[精确普通回归](exact/ordinary.xml)、[组合普通回归](support/ordinary.xml) 及本机回环脚本。此次为 HTTP/MCP 与单测复验。#1184 的既有原生停付截图另见 [正式 PR 的截图与回放](https://github.com/ganjmeng/ComfyArt/pull/1184)。

使用项目测试依赖和精确 checkout 运行普通路径。`S8_TEST_PYTHON` 与 `S8_TEST_PYTHONPATH` 可指向已有环境。

```bash
bash fixture/run-ordinary.sh /path/to/pinned/ComfyArt /tmp/1207-ordinary-replay
```
