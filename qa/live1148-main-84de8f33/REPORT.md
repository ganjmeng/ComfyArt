# KuroBrew 锚点复跑

2026-12-06 00:17 Asia/Shanghai。ComfyArt `main@84de8f33d891022a4211e735701bfba7602c631c`，含 #1150。Lovart 使用 `c8aefa7e625d1d9c3aa3f282eaf23828660f1c27` 的固定基线。 [Lovart 原始记录](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/notes.txt)

同一份中文 KuroBrew brief，从技能广场进入空白画布。两边采用单页长滚动首页、直接给一个方向、中英双语。ComfyArt 首轮一张问题卡，零预选，提供自填。范围是多选页面类型，方向选项是不同美术风格。两个问题的选项结构与 Lovart 不同，本轮用自填保持答案相同。 [Lovart 首问](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/05-turn1-top.png) · [ComfyArt 首问](01-comfyart-question.jpg) · [答案](02-comfyart-answers.jpg)

## 首张锚点

| Lovart 基线 2016×1344 | ComfyArt 主干 2352×1568 |
| --- | --- |
| ![Lovart KuroBrew 锚点](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/originals/turn2-01.png) | ![ComfyArt KuroBrew 锚点原图](comfyart-anchor.png) |

- **#1148 路由与比例通过。** 确认卡只列一张 3:2 锚点。Auto 明确跳过不能满足 ±1% 画幅容差的 Recraft V3，选中 `openai/gpt-image-2.6-flare/text-to-image`。报价使用 2048×1366 锁定目标，实际 PNG 为 2352×1568，正好是 3:2。 [报价卡](03-comfyart-quote.jpg) · [画布](04-comfyart-canvas.jpg)
- **#1149 视觉验收仍待进行。** 主干图保留了双产品、暗调工业光和可读英文品牌名。Lovart 将产品摆在带反光的纹理台面上，字标刻在产品。主干图出现高台，画面左下有双语标题和 brief 未提供的中文品牌名。此次实跑版本为主干 `84de8f33`，PR `fd632c46` 的模板表现须单独确认。
- **仅提交一张。** WaveSpeed 报价和实际余额差额均为 US$0.09。DeepSeek 应用账本记录 9 次调用共 US$0.053158，两项合计 US$0.143158。后续四张图的 42 credits 报价已取消。 [取消后画布](05-comfyart-stopped.jpg)
