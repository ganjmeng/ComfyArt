# #1213–#1215 Lovart 历史卡来源复核

从 11 月 5 日的冻结广场 Feed 读取 671 张卡的模板、示例尺寸和技能版本。固定标题、地名和书名的字面查询均零命中。查询范围限于卡片元数据。同案结果仍需要项目会话、对应交付轮次以及可复核原件。 [冻结输入](https://github.com/ganjmeng/ComfyArt/blob/0c965108c604e39db705f9ff7c5fef91131cb0ad/lovart-raw/2026-11-05/feed-list.json) · [机器回执](receipt.json)

| 票 | Lovart 卡 | 与冻结简报的差异 |
| --- | --- | --- |
| #1213 稚拙插画 | Childlike Daily Doodles `2teb665h9szk`、Naive Editorial Character Generator `2qapfgd34fsw` | 前者含黑白粗线与留白，示例 1536×2048，描述提及日常事件但归档表单仍标图像必填。后者偏职业人物和蜡笔色。没有匹配「今日续命」、零参考方图和双手投糖的原件。 |
| #1214 营造 | City Architectural Field Archive `2pv4e5kg0fsw`、Photo to RISO Editorial Poster `2pacb1eevqww` | 前者支持城市档案重构，后者采用一半实照、一半 RISO。冻结简报要求完整保留同一迪化街照片及四组固定繁体文案。 |
| #1215 布艺 | Felt Pet Portrait `2uvfbra4r280` | 可借鉴毛毡叠层和针脚。归档输入为宠物照，唯一示例为 2048×1152。冻结简报是零参考、方形、书封和实体剪刀。 |

右侧实付反例继续保留。#1213 原生比例稿仅有一只手能连续追踪至同一方糖。#1214 原生稿保留来源照片，实付模型图仍重画小招牌。#1215 实付图的剪刀尖出画。三条同案验收仍为 HOLD。 [真图和源图复核](../911-native-vs-generated-hold-20261208/README.md)

下载冻结输入后运行 `python replay.py path/to/feed-list.json`，stdout 可与 `receipt.json` 逐字节比较。本轮零外部生成、零新增费用。
