# #1134 PPT 封面完整离线门禁

仓库官方 `scripts/gate.sh` 在完整检出的 `612eb471a0b6ed18801f08783dbcff827633e775` 上结束，退出码为 **1**。TypeScript 检查和本地构建通过。与上一轮完整基线 `5d94975fb83f59e9ceb078b274ae13a873bd998f` 逐项核对，本轮三项 PPT 封面合同检查由失败转为通过。其余 88 项未通过的用例均与此前同名、同状态，没有新增未通过项。

| 阶段 | 收集 | 通过 | 失败 | 设置错误 | 跳过 | 用时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,538 | 6,436 | 16 | 56 | 30 | 379 秒 |
| E2E | 214 | 198 | 12 | 4 | 0 | 480 秒 |

[精确计数与基线差异](results.json) · [88 个失败或设置错误的完整 node ID](failures.tsv)

## 归类

- UNIT 的四个 SVG 下载、隔离及缩略图失败复现旧基线。本轮 Playwright UNIT 有 67 个用例访问 `file://` 被 Chromium 管理员策略阻止。串行 UNIT 的一个用例要求系统未安装的 Google Chrome 发行版。
- E2E 的 11 个媒体用例需要固定版本的图片或视频。四组各取一个代表用例，先前以仅本机合成 WebP/MP4 对照，在 `84de8f33` 和 `612eb47` 均通过。英文问题卡的文字范围在旧基线和本轮均越过允许边界 `0.84375` CSS 像素。另四个 #709 设置错误也来自 `file://` 策略。
- 通过的三项 PPT 检查是 `test_c5_production_instructions_presets_inputs_dialog`、`test_c5_lock_specific_guards`、`test_c5_hardmax_examples_featured_cover`。它们覆盖技能提示与入口、输出限制及示例/封面合同。

本报告使用完整检出的门禁作为正式结果。同一 SHA 的较早稀疏检出因缺少测试夹具出现收集错误，随后被中断并退出 `130`，相关计数排除在外。测试生成的画布文件留在本地，完整工作树已恢复干净。

本轮真实供应商调用及费用均为零。AURA·K 同 brief 的真实 16:9 封面生成和标题排版效果对照仍待验收。[已有问询和报价的本机模拟证据](https://github.com/ganjmeng/ComfyArt/blob/ee9933fa133fe6df9f113eaef87d89c9e58ed536/qa/offline1133-cover-32d407a/REPORT.md)
