# #1174 `b6f655b` 托管完整门禁

标准 Ubuntu 22.04 runner 在只启用回环接口的独立命名空间运行原版 `scripts/gate.sh hosted1138 --require-node`，退出码 0。检出 `b6f655bbef1293eaa87778a9ea948daf983251b9`、源码树 `1e7d9d3d4d6b6054a2e710d65df181529914b84e`、`dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`，工作流提交为 `5e515cd590ffb538204a9625ba942fcd2da36aaf`。 [原始输出](stdout.log) · [环境](runtime.txt) · [Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47580912405/job/145864908504)

UNIT 收集 6,782 项，6,756 通过，26 跳过，零失败、零设置错误。E2E 218 项全部通过，TypeScript 和 Vite 通过。压缩包 SHA-256 与 GitHub 上 artifact `15959365172` 的 digest 一致。 [测试统计](gate-counts.json) · [异常清单](gate-exceptions.tsv) · [压缩包哈希](artifact-sha256.txt)

同提交使用 #1138 完整原 brief 的定向 Chromium 回放仍发现主产物计数拦截已批准短循环。候选已修订，并单独复验完整 brief 与启动新 SHA 轮回。 [完整 brief 旧失败](https://github.com/ganjmeng/ComfyArt/blob/46a66842ca1197572f51f19dcde293de0a82f815/qa/offline1174-full-brief-block-b6f655b/REPORT.md) · [当前 Chromium 证据](https://github.com/ganjmeng/ComfyArt/blob/34a56ace4b624acd2ce4728ef8d56fe774fbf5a8/qa/offline1174-exact-brief-10c5982/REPORT.md)
