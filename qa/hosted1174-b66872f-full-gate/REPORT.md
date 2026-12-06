# #1174 b66872f 托管门禁

Ubuntu 22.04 托管 Runner 仅启用回环接口运行原版 `scripts/gate.sh hosted1138 --require-node`，退出 1。被测提交 b66872f1a3df7ec26e9bc4cae02cb76432ecfe65，源码树 0cbc05f1fb4e596b3c9404c2e0aeedb724b456c6，dist 树 dc70599da7de4e04cb7d4ec7e0a0f554edace14c，编排提交 3aec75ed66e33e03942095f433025b4d2775dc97。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47588259733/job/145888310198) · [环境](runtime.txt) · [原始输出](stdout.log)

| 检查 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,796 | 6,768 | 2 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript 与 Vite 通过。此前的 Claude Code 四次付费上限回放通过。两条失败均来自 `test_lost_browser_reply_is_unknown_from_mcp_through_usage_and_replay`，覆盖页面沉默与页面关闭。夹具创建了内置聊天、绕过实际轮次启动，又使用没有内部服务头的基础 LocalLlmProvider 发真实 HTTP 请求。当前门禁于是正确把请求视为无活跃回合的外部付费调用，并在提交前拒绝。生产内置提供者 AgentLlmProvider 发送内部服务头。两条失败保留在本轮原始输出中。 [逐项失败](gate-exceptions.tsv) · [UNIT 原始失败栈](UNIT.pure.log) · [GitHub 原档 SHA-256](artifact-sha256.txt)

所有媒体均使用本机模拟，真实供应商费用为零。
