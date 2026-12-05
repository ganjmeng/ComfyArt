# #1154 WaveSpeed 终态超时完整离线门禁

仓库官方门禁在完整检出的 `d734580458747bfc02253facc65b2feb16bedcb3` 上结束，**`GATE_EXIT=1`**。TypeScript 检查和构建通过。按完整 node ID 核对，88 个未通过项与 #1134 完整门禁 `612eb471a0b6ed18801f08783dbcff827633e775` 同分桶、同状态。其余 4 个失败均已在 #1154 的精确主干基线 `9db927553255a86a232e4efd698da977db7cac9e` 独立复现。现有对照未发现只在 #1154 出现的未通过项。

| 阶段 | 收集 | 通过 | 失败 | 设置错误 | 跳过 | 用时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,547 | 6,441 | 20 | 56 | 30 | 376 秒 |
| E2E | 214 | 198 | 12 | 4 | 0 | 498 秒 |

[精确计数与分桶](results.json) · [92 个失败或设置错误的 node ID](failures.tsv)

## 失败归属

- 复现 #1134 完整门禁的 88 项包括 71 项 Chromium `file://` 管理员策略拒绝、1 项 Google Chrome channel 缺失、4 项 SVG 隔离或预览失败、11 项固定媒体未加载，以及 1 项英文问题卡文字范围超界。英文几何断言与先前一致。此轮未改浏览器策略。
- 相对 #1134 多出的 4 项是重复调用保护用例、品牌分阶段审批的 `agent_loop` 和 `local_llm` 两种参数、locale 规范化哈希检查。取包含这些失败的 10 个定向用例独立对照，旧主干 `84de8f33d891022a4211e735701bfba7602c631c` 全部通过，`9db9275` 为 6 通过、4 失败。四项归入主干待修，#1154 门禁仍为红色。

## #1154 同一 brief 的界面证据

一次本机模拟编辑让 WaveSpeed 返回终态超时。修复前只显示通用失败提示，修复后显示模拟任务号和可能扣费金额。当前候选的已提交安装包在另一次 Chromium 复验中也只发送一次 mock 编辑。真实供应商调用和费用均为零。[修复前](https://github.com/ganjmeng/ComfyArt/blob/e2d3c069e28b5b14feab177fea40d1b04d7ccd2d/qa/offline-ws-timeout-f7639f2/before.png?raw=1) · [同 brief 修复后](https://github.com/ganjmeng/ComfyArt/blob/e2d3c069e28b5b14feab177fea40d1b04d7ccd2d/qa/offline-ws-timeout-f7639f2/after.png?raw=1) · [当前候选截图与打包审计](https://github.com/ganjmeng/ComfyArt/blob/6e3beca4c7031e760fd30be11c0dade4460baa24/qa/offline1154-main-d734580/REVIEW.md)
