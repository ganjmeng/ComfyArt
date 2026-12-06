# #1091 Before & After · #1092 Chromium 验收

候选 `cc678f3de0914c2ca79d6e2cc66ad368f979a72f`，整树 `536a5a484d060d92058db8cc780a82dfac7aac9d`，打包树 `a64edaa36018cba320c26d7f124f320f32354ef5`。Chromium 使用候选提交中的前端和实际 ComfyArt HTTP/MCP。上游模型由脚本提供工具调用，图像供应商与所有媒体均为本机替身。未调用真实供应商，实际费用为零。

这次提交相对上一候选只补了广场字段测试缺失的室内与建筑可视化双语行。产品源码和前端构建相同。以下截图与回执在新提交上重新捕获。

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

## 入口修复复验

`cc678f3d` 恢复 #687 双语测试中的室内与建筑可视化标题数据。产品、打包树与上一正式候选 `e5f03028` 一致。首轮门禁与失败归因见 [e5 门禁](../offline1092-e5f-before-after/REPORT.md#首轮托管门禁)。当前正式候选与同产物对照分别在 [托管矩阵](https://github.com/ganjmeng/ComfyArt/actions/runs/47608522024) 重跑。供方复跑继续使用本机替身。 [固定回归记录](../regression-cases/runs/cc678f3-1091.json) · [上传原件回放](uploaded-anchor/REPORT.md) · [历史原图哈希](frozen-input-provenance.json)

本机 Playwright 跑过 `tests/test_e2e_skill_fields_687.py` 全文件 5 条（包含原来两条中英文失败），以及当前提交的项目输入框入口。 [双语用例结果](bilingual/browser.xml) · [本提交入口截图](entry-cc678/plaza-entry.png)
