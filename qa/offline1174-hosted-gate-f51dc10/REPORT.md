# #1174 `f51dc10` 托管完整门禁

GitHub Actions 标准 Ubuntu 22.04 runner 固定检出 `f51dc101d764015b0ba27b4ce44fcf314ad47dcf`，校验源码树 `b52eed74ba4d87de9f52b83baac9ff2508b2547c` 和 `dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。工作流提交为 `3876c8363ee5712dd651f27d8993aef588d19538`，在仅启用回环的命名空间执行原版 `scripts/gate.sh hosted1138 --require-node`，退出码 **0**。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47584554208/job/145876439006) · [原始输出](stdout.log) · [运行环境](runtime.txt)

| 检查 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,791 | 6,765 | 0 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript 和 Vite 通过，门禁记录 462 个 Node 用例。Linux 内核 `6.8.0-1073-azure`，Node `24.22.3`，Python `3.12.16`，Playwright `1.62.0`，Chrome `158.0.8127.88`。下载的证据压缩包 SHA-256 与 GitHub artifact `15960326470` 的 digest 一致。 [统计](gate-counts.json) · [异常清单](gate-exceptions.tsv) · [构建日志](build.log) · [压缩包哈希](artifact-sha256.txt)

同提交的精确原 brief 和附加参考变体另有两条真实 Chromium 回放。可用整包产生两次有序模拟提交，不可用的参考组合零询价、零提交。真实供应商费用为零。 [原始请求和截图](https://github.com/ganjmeng/ComfyArt/blob/d1eb69cd0aa3b226ca23f2ad9dc137ea8aca9f70/qa/offline1174-ref-preflight-f51dc10/REPORT.md) · [完整门禁的游戏美术画布](game-art-placed.png) · [完整门禁的前后对照画布](before-after-placed.png)
