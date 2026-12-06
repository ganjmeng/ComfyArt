# #1174 `0d409ef` 原版托管门禁记录

同提交在 GitHub Ubuntu 22.04 runner 执行原版 `scripts/gate.sh hosted1138 --require-node`，仅启用回环网络，门禁退出 1。固定被测提交 `0d409ef76b34e4a681dab5915c1613f3f866257d`，源码树 `a03dd8a83c3eb682c424a16c9d184a6686f1051e`，构建树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。工作流提交为 `83dea64936460d3438a21201155795c592cf8d6c`。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47586500224/job/145882643369) · [原始输出](stdout.log) · [运行环境](runtime.txt)

| 检查 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,795 | 6,768 | 1 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript 与 Vite 通过。英文 Claude Code 模拟上限回放先记录 `used 4 of 4, stopping`，后续仍收到第五次模拟提交。确定性本机 HTTP 再现了清理回合后的迟到请求放行：guard 移除后，旧外部聊天工具调用仍进入媒体处理器。相同放行分支在先前实现中已存在。模拟任务使用本机替身，真实供应商费用为零。 [失败测试和日志](UNIT.pure.log) · [测试统计](gate-counts.json) · [原始 ZIP 哈希](artifact-sha256.txt)

后续在 b66872f1a3df7ec26e9bc4cae02cb76432ecfe65 拦截聊天回合清理后的外部付费工具请求。closed-cli-guard-before.log 展示旧代码的确定性 HTTP 反例。closed-cli-guard-regressions.log 记录后续修复的 141 项定向回归，本目录的其余原版门禁结果对应 0d409ef。
