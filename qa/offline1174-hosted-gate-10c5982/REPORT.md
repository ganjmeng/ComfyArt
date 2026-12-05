# #1174 `10c5982` 托管完整门禁

GitHub Actions 的 Ubuntu 22.04 runner 固定检出 `10c5982ad49ca82bfb79cec63b6170cabb57865c`，校验源码树 `c5b2ab98dafb90afd1c9afa153f9b6d96638c04e` 与 `dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。工作流提交 `0cc67b379df2dc0af5ddaf1755e6c183f0ce9456` 在仅启用回环的网络命名空间运行原版 `scripts/gate.sh hosted1138 --require-node`，退出码 **0**。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47582171281/job/145868891335) · [原版门禁输出](stdout.log) · [运行版本](runtime.txt)

| 检查 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,783 | 6,757 | 0 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript 和 Vite 通过。门禁记录 462 项 Node 用例。Linux 内核 `6.8.0-1073-azure`，Node `24.22.3`，Python `3.12.16`，Playwright `1.62.0`，Chrome `158.0.8127.88`。压缩包 SHA-256 与 GitHub artifact `15958932690` 的 digest 一致。 [统计](gate-counts.json) · [异常清单](gate-exceptions.tsv) · [构建日志](build.log) · [压缩包哈希](artifact-sha256.txt)

托管门禁的前后对照和游戏美术画布使用本机生成夹具。同提交另有 #1138 的完整原 brief Chromium 复验，与真实 Lovart 静帧证据及修复前失败回执一起归档。两次运行真实供应商费用均为零。 [游戏美术画布](game-art-placed.png) · [前后对照画布](before-after-placed.png) · [#1138 完整 brief 复验](https://github.com/ganjmeng/ComfyArt/blob/34a56ace4b624acd2ce4728ef8d56fe774fbf5a8/qa/offline1174-exact-brief-10c5982/REPORT.md) · [此前完整 brief 失败](https://github.com/ganjmeng/ComfyArt/blob/46a66842ca1197572f51f19dcde293de0a82f815/qa/offline1174-full-brief-block-b6f655b/REPORT.md)
