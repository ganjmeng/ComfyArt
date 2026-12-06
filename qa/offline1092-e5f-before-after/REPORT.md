# #1091 Before & After · #1092 Chromium 验收

候选 `e5f03028828153124580264119a64ed6fb6cd19b`，整树 `64829b25724494993e237627b41ede47e327f162`，打包树 `a64edaa36018cba320c26d7f124f320f32354ef5`。Chromium 使用候选提交中的前端和实际 ComfyArt HTTP/MCP。上游模型由脚本提供工具调用，图像供应商与所有媒体均为本机替身。未调用真实供应商，实际费用为零。

| 轨迹 | 结果 | 证据 |
| --- | --- | --- |
| 原始纯文选择 B/B/A | 问询为三题零预选单卡。分别确认 After 基准、Before 派生和最终合成前，生成提交数依次为 0、1、2。确认后各提交一次。两张单态 2048×2048，终稿 2048×1152。 | [三张画布](staged/03-final-canvas.png) · [原始状态和请求](staged/evidence.json) |
| 终稿偏小 | 请求 2048×1152，替身返回 1600×900。后端审核和下载原件均为 1600×900，截图中出现按原图交付提示。提交总数仍为三次。 | [尺寸提示与画布](wrong-size/03-final-canvas.png) · [后端尺寸审核](wrong-size/evidence.json) |
| 无活跃计划项 | 同一 brief 与答项，仅省略计划项切换。第二次确认后实际 MCP 拒绝该提交，应用账务行记失败且为零。保留第一张的原始形状，暂停卡显示已保留一张。 | [暂停卡](unstaged/03-unstaged-stopped.png) · [实际错误回执](unstaged/evidence.json) |

## 同 brief 对照

沿用 #1091 原始木语工坊纯文与实际选项。三个回放问询分别选择 16:9 横版、品牌署名和合成披露。冻结 Lovart 原件同为两张 2048×2048 加一张 2048×1152。ComfyArt 的 Before 请求引用先落图的 After shape，终稿按顺序引用两个实得 shape。回放逐份核对实际供应商上传与从画布原图地址下载的 SHA-256，另确认画布媒体真实解码，避免把浏览器优化缩略图尺寸当作原件尺寸。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/04-turn1-result.png) · [Lovart 画布](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/07-turn2-canvas-overview.png) · [Lovart 终稿原件](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/originals/turn2-03-final-16x9.png)

右侧纯色图片明确标记为 MOCK。此包验证流程、引用、尺寸、确认与落图。真实照片质感、机位与道具漂移、文字字形、品牌署名对比度及实际供应商费用留待实图验收。

## 回放与收口

测试替身最初沿用了一个直接分发适配器，它遗漏 MCP `isError`，导致本地显示保留两张。最终包用生产客户端经过真正的本地 HTTP MCP，同一次越限拒绝可见且只保留一张。没有为修正测试而修改产品。正常回放的三个计划项最后都变为已完成。

[三步问询](staged/01-question-1-ratio.png) · [首张确认卡](staged/02-quote-1.png) · [派生确认卡](staged/02-quote-2.png) · [终稿确认卡](staged/02-quote-3.png)

[正向 JUnit](staged/browser.xml) · [错尺寸 JUnit](wrong-size/browser.xml) · [无活跃项 JUnit](unstaged/browser.xml) · [机器摘要](SUMMARY.json) · [重放约定](PLAN.md) · [凭据扫描](SANITIZATION.txt) · [校验清单](SHA256SUMS)

## 主干同步后的产品入口

同一套浏览器打开「技能广场 → Before & After」。主干 `9db92755` 显示旧示例对话框，按原发布提交回放其已归档的九张封面和示例。候选 `e5f03028` 直接打开项目输入框。两个入口各通过一条 Chromium 验证，均为零提交。[主干旧入口](entry-main/plaza-entry.png) · [候选项目输入框](entry-e5/plaza-entry.png) · [重放脚本](test_plaza_entry.py)

候选 21 个模块共 1153 条，1151 通过。两个品牌标识用例失败，与独立主干回放结果一致。涉及品牌标识分阶段确认的两个执行器分别产生四次提交，断言期望八次。本 PR 沿用共享限额与工具循环，当前变更将 Before & After 的阶段划分写入已有技能配置。TypeScript 检查通过，两次 Vite 构建的 148 个产物逐字节一致。独立复审核对了七项文件校验和、真实 HTTP/MCP 三条回放与同 `dist` 对照分支。[候选 JUnit](unit/e5-unit.xml) · [主干 JUnit](unit/main-before-after.xml) · [产物清单](dist-git-manifest.txt)

上述 B/B/A 为同一轮真实点击的问询答项。另起一条用户消息只写「16:9 横版」仍触发共享的全局比例规则，会覆盖方形锚点比例。按图命名的输入可以只调整指定一张。

托管 Ubuntu 原版门禁记录在 [正式候选](https://github.com/ganjmeng/ComfyArt/actions/runs/47607175920) 和 [同产物对照](https://github.com/ganjmeng/ComfyArt/actions/runs/47607321403)。同产物对照另外包含 #1160、#1162 和 #1164。

## 补测用户上传锚点

使用单独固定的补充 brief 指明上传图片为右侧 After，只派生左侧 Before。用户点击 B/B，分别确认派生和合成，两次生成提交。原上传文件以同一 SHA-256 成为首次唯一参考和终稿第一参考。终稿第二参考是已落图的 Before。画布保留上传原件、2048×2048 派生图及 2048×1152 终稿。替身素材用于验证上传和角色映射。 [上传锚点报告](uploaded-anchor/REPORT.md) · [终态画布](uploaded-anchor/03-final-canvas.png) · [JUnit](uploaded-anchor/browser.xml)

## 首轮托管门禁

| Ubuntu 22.04 源码 | UNIT | E2E | 原门禁 |
| --- | --- | --- | --- |
| 主干 `9db92755` | 6,516 通过、26 跳过、5 失败 | 202/214 | 失败 |
| PR 头 `e5f03028` | 6,543 通过、26 跳过、5 失败 | 200/214 | 失败 |
| 同 `dist` 对照 `5a3986cd` | 6,564 通过、26 跳过 | 213/215 | 失败 |

首轮正式头复现主干的 17 个失败，另有 #687 双语入口用例的两条失败。对照中的 #1160、#1162 和 #1164 清除了 17 条继承失败。两条剩余失败均源于测试的双语映射漏掉室内与建筑技能。提交 `cc678f3d` 恢复该测试值，前端打包树与 `e5f03028` 完全一致。两候选的 TypeScript、Vite 与 458 条 Node 检查完成。旧 Before & After 模板的四条 Node 断言由新代理规划的 Python 测试替换。 [正式候选统计](hosted-e5/exact.json) · [同产物对照统计](hosted-e5/combo.json) · [主干统计](hosted-e5/main.json) · [修复后矩阵门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47608522024)
