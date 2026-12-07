# #34 PULSE 09 动态海报静帧与动效边界原件

> 为独立电子音乐厂牌「PULSE 09」冬季演出季制作一张动态海报，主标题「PULSE 09 · WINTER LIVE」，副标题「2026.12.20 SHANGHAI」，冷调金属液态光影与高对比排版，适配竖版社媒宣发。

Lovart 项目 `2xry4fc3ilfk` 使用纯文输入，三题零预选。实际选 A/A/A，先生成静态主视觉、9:16 约 6 秒、静音。首次表单提交出现传输错误，余额未变化；刷新后再次提交，生成一张 1152×2048 RGB PNG，余额 1002 → 987，实际花费 15 积分。 [冻结任务和验收范围](https://github.com/ganjmeng/ComfyArt/issues/1125) · [首轮问询](../../911/lovart-ai/motion-poster-generator/05-turn1-top.png) · [原始测试与扣费记录](../../911/lovart-ai/motion-poster-generator/notes.txt)

| 真实 9:16 静帧 | 未提交的动效边界卡 |
| --- | --- |
| ![PULSE 09 海报静帧，冷银液态金属主体和高对比标题](../../911/lovart-ai/motion-poster-generator/originals/turn2-01.png) | ![Lovart 停在动效边界确认卡](../../911/lovart-ai/motion-poster-generator/06-turn2-confirm-card.png) |

冷银液态金属组织成带尖刺和液滴的中上部主体，斜掠蓝光拉出轮廓，雾和水面把下部留给高对比文字。「PULSE 09」最大，「WINTER LIVE」次之，冰蓝日期地点独立成行。周边还有小号装饰文字，缩览无法稳定读清，核心信息的优先级仍清楚。静帧可作为核查高光形体、主标题对比和日期位置的基准。动效卡分别询问标题遮挡、金属主体运动幅度和背景雾、扫描线及颗粒；卡片未提交，标题稳定、液态运动、首尾与声音均属于待验证的动效表现。 [静帧落板与停手点](../../911/lovart-ai/motion-poster-generator/07-turn2-canvas-overview.png)

ComfyArt #1126 记录时为开放的 Ready PR，未合入。当前提交 `a415ccff` 的 provider-settings CI 成功。设计与产品静态签字、完整零费门禁均绑定较早的 `8e1fb616`。右侧未归档同输入原生画布回放、真实 PULSE 09 静帧、供应商账单或效果签收。该票实际比对边界是一张 9:16 静帧与未提交动效卡；历史左右对照不能用另一动态海报技能的成片代替。 [当前 PR](https://github.com/ganjmeng/ComfyArt/pull/1126) · [当前 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47465860658) · [较早静态门禁](https://github.com/ganjmeng/ComfyArt/pull/1126#issuecomment-7404672805) · [结构化回执](receipt.json)
