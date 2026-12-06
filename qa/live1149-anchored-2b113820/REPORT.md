# KuroBrew 锚点与引用链真实复测

2026-12-06 UTC。候选 `2b1138204ac621c5554cd6747c7df9ff99fdf961`，源码树 `ab80ead02493b20ffed515ef0eacb56abaa934f8`，dist 树 `cc997072f595120dbe375341670cf37f72f4a28a`。用例 `pw-kurobrew-anchor` v1，从打包的技能广场开始，实际 Chromium、DeepSeek 官方 Flash、WaveSpeed，浏览器验证 1 项通过，用时 92.90 秒。 [冻结输入与各轮记录](../regression-cases/cases.json) · [PR #1149](https://github.com/ganjmeng/ComfyArt/pull/1149)

![左为 Lovart 同 brief 冻结原图，右为 ComfyArt 实跑原图](anchor-comparison.jpg)

![供应商原图上的两个 KuroBrew 字标](anchor-wordmark-details.png)

同一中文 brief 及三项答复。实际问询零预选，确认前零生成。首份报价 9 积分，一张 3:2 锚点。确认后 WaveSpeed 收到恰好一条 GPT Image 2.6 Flare 3:2／2K 生成请求。实际原图 PNG 2352×1568，和交付画布的资产字节一致。壶和磨豆机各有准确的 `KuroBrew`。两图均以平视暗调的双产品为主体，Lovart 使用透明料斗款，ComfyArt 使用手摇款。 [问询](question.png) · [确认卡](quote.png) · [实际画布](anchor-canvas.png) · [原图](anchor-original.png) · [原图与截图校验](images.json)

锚点落图后发生第二次报价。四行分别是 4:5 温控壶、1:1 细节、16:9 使用场景和 9:16 磨豆机。四行都以 `content` 模式引用返回的同一个实际画布锚点。42 积分卡取消返回 HTTP 202，终态为 `user_stop:quote_declined`。后续图未提交，四张延伸图及双语页面视觉待实际验收。 [实际后续报价](unapproved-followup.png)

| 候选与结果 | WaveSpeed 钱包差额 | DeepSeek 官方用量估算 | 小计 |
| --- | ---: | ---: | ---: |
| `fd632c46` 锚点交付，缺少字标 | US$0.09 | US$0.00699554 | US$0.09699554 |
| `208d6692` 发现过早引用占位符，零生成 | US$0.00 | US$0.00342468 | US$0.00342468 |
| `2b113820` 锚点字标及延伸报价引用通过 | US$0.09 | US$0.00575648 | US$0.09575648 |
| 合计 | US$0.18 | US$0.01617670 | US$0.19617670 |

供应商原图 SHA-256 为 `a0d1a96a004868c64082add25464f0b0432976605b463d1ff7bbef8e2ec37e25`。Lovart 历史原图 2016×1344，SHA-256 为 `41e053415fdf246fec929fe772356f32b5ec029a0e14ce4234c18bfc9c5389a7`。 [Lovart 冻结原图](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/originals/turn2-01.png)
