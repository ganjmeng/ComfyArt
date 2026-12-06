# #1174 361578e 托管完整门禁

GitHub Ubuntu 22.04 Runner 在只启回环的网络命名空间运行原版 `scripts/gate.sh hosted1138 --require-node`，整体退出 0。被测提交 361578e3277800a08764a503c5bf30c144061d10，源码树 4bca0d28ad778f18a93ea5ae9447fa72373c6c4b，dist 树 dc70599da7de4e04cb7d4ec7e0a0f554edace14c，编排提交 46c3cdf09c630202baef85e0d63e8b560147bc6a。 [同提交托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47589992570/job/145893868996)

| 范围 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,796 | 6,770 | 0 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript、Vite 及 462 项 Node 单测通过。旧 CLI 回合清理后的迟到付费请求在提交前被拒绝。两条真实内置 MCP 丢回执用例在原超时、去重和账务断言下通过。所有媒体调用均为本机模拟，真实供应商费用为零。

原始 Actions ZIP 的 SHA-256 为 `3d90ebd18fdc1321122130e72be5a00732564cd3a1c2d907a5d4714b7f5022b0`。 [门禁原始工件](https://github.com/ganjmeng/ComfyArt/actions/runs/47589992570/artifacts/15962333340) · [统计](gate-counts.json) · [同提交实际 Chromium 截图和结果摘要](../offline1174-terminal-refusal-361578e/REPORT.md)
