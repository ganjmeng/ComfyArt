# #911 最新本地组合的完整门禁

本地组合 `ede08248c3f88365977324b5c628da123011c10f` 在 `afe242022595d2a6e3706756357ce132806be982` 上应用 #1160 `88f3a1498be0cb06f8b7fa36528e3f1b99d2be60` 的三文件补丁。祖先包含 AURA·K PPT、PULSE-84 CRT、商城放大档位和跨文件系统门禁依赖暂存更新。`dist` 树为 `dc3be69a8b72847844956284496a2c96b6767f76`。 [提交构成](composition.txt)

在隔离工作树运行仓库原有 `scripts/gate.sh 911-aggregate-round4`。门禁预检实际走通了依赖复制回退。TypeScript、Vite 构建与 E2E 通过。UNIT 4 项失败，门禁整体退出 1。 [完整终端输出](gate-transcript.log) · [统计 JSON](gate-counts.json)

| 阶段 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,705 | 6,671 | 4 | 0 | 30 |
| E2E | 217 | 217 | 0 | 0 | 0 |

UNIT 包含 462 条 Node 测试。四项失败与 `fc27691` 的测试节点完全一致，均要求运行实际 SVG 文件及网络隔离。当前 Cloud Linux 6.18.64 执行器返回 Landlock `ENOSYS`，用户命名空间的映射文件为只读。四个测试涉及的 SVG 和缩略图模块、两份测试文件与托管基线逐字节相同，WaveSpeed SVG 下载实现的 Python AST 也相同。 [失败节点](gate-exceptions.tsv) · [当前执行器探针](host-runtime.log) · [源码比较](svg-source-comparison.log) · [UNIT 原始日志](UNIT.pure.log) · [E2E 原始日志](E2E.pure.log)

独立的 Ubuntu 22.04 托管作业已通过 4 项生产隔离检查及 1 项失败时拒绝检查。该作业验证了 SVG 影响范围。本记录对应完整组合在当前 Cloud 执行器上的原版门禁。 [托管检查与检出树](https://github.com/ganjmeng/ComfyArt/blob/c33d807246c372bb2493a8e3caeafac84e29ea97/qa/offline826-hosted-81725b6/REPORT.md)

`afe2420` 的本机浏览器样例保留了 AURA·K、PULSE-84 的问询卡、报价、实际模拟请求和画布截图，以及三档放大的请求记录。`88f3a14` 的独立浏览器样例验证双语参数拒绝和品牌同 brief 三阶段批准。真实供应商调用和费用均为零。 [固定 brief 回放](https://github.com/ganjmeng/ComfyArt/blob/0d0b14196145598a475805b317c061aaa739f7ef/qa/offline911-integrated-replay-afe2420/REVIEW.md) · [共享完成摘要回放](https://github.com/ganjmeng/ComfyArt/blob/bc9ae329621893e69338ef6cb2273ee6a8fd1744/qa/offline1160-presubmit-completion-88f3a14/REVIEW.md)

该门禁运行生成的浏览器样例展示 1920×1080 模拟图进入画布。 [浏览器截图](gate-before-after-placed.png)
