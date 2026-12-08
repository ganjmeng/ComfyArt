# MCoT #1226 · 外部同名 Skill、参考图和局部编辑组合回归

组合候选 `fcd6b5af` 包含 `6367679b` 与 #1227 的 Skill ID 实现。合成保留已有准备参考备注和重发行为。用两份同名 QA ZIP 验证选中包的精确 ID 及附件规则，经正常素材和 Composer 入口走共享工具。

![已选外部 Skill 和操作员准备的实付对照参考](native-skilled-reference.jpg)

- 用已实付 A 作为显式构图对照，用 B 作为项目 Brand Kit 参考。两者均经应用回读 SHA 核真。
- 已选 ZIP 的同名对照包有不同的附件内容。模型首轮按 A→B 收两张参考及 A 的用途备注。共享工具读取目标包的指令和附件，按 B 的主色创建 640 px 固定宽度的可编辑文字层。
- 项目重开后走历史对话入口继续原会话。无需重新点 Skill，工具从历史恢复精确包 ID。当前消息只携带活动套件 B，A 保留在原会话记录。改字复用原文字层 ID，色值、位置、宽度和两个 PNG SHA 保留。

![重开原会话后在同一层改字](branded-edit-after-reopen.jpg)

这是应用和规划链路的回环回归。原始 A、B 是归档的实付方向图。测试文字是 QA 文案。两轮独立 Chromium 回执逐字节一致。两项既有后端测试覆盖 Skill ID 与准备参考备注。测试没有提交任何供应商操作。新生成成品、不同交付阶段的审美及品牌一致性继续单独验收。

[阶段真图对照](https://github.com/ganjmeng/ComfyArt/pull/1100#issuecomment-7524295852) · [构建](pins.json) · [回执](brand-external-receipt.json)
