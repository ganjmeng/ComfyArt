# #42 AURA·K 真实发布会封面

在 PR #1134 的 `e493c1180cee1ced4ad69bb0a8bfa89abde20f71` 上，用真实 Chromium、DeepSeek Flash 和 WaveSpeed 完成一张 16:9 发布会封面。真实画布尺寸为 2048 × 1152。原图为 2560 × 1440，按原比例缩到画布尺寸，裁切 0 像素。自检记录目标 1 张、生成 1 张、落板 1 张、缺失 0 张。 [真实原图](comfyart-provider-original.png) · [画布交付图](comfyart-cover.png) · [画布截图](canvas.png) · [浏览器结果](browser.xml)

![Lovart 实际 3:4 产品主图与 ComfyArt 实际 16:9 发布会封面](comparison.jpg)

Lovart 冻结归档在 Agent Plus 门槛前花费 15 积分，交付 1536 × 2048 声学柱产品主图。ComfyArt 成片是完整的横向封面。左侧准确排出 AURA·K 和「新品发布会」，右侧使用本次独立生成的低矮扬声器。两侧均采用午夜深蓝、钴蓝标记光和冷色产品光。参考范围为色彩、产品氛围与封面交付进度，Lovart 当轮的完整横版未生成。 [Lovart 原图](lovart-product-hero.png) · [冻结问询和素材记录](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/notes.txt)

| 步骤 | 实际观察 |
| --- | --- |
| 澄清 | 原 brief 后出现零预选问询。沿用 Neo Editorial Studio、午夜深蓝加钴蓝、自填只先生成 1 张 16:9 封面、未来对比页用合理占位参数。真实问询中单列的版式选用左文右产品。 [问题](question.png) · [实答](answers.png) |
| 恢复 | 首次夹具未识别独立的版式题，在提交答复前停止。第二次答复进了原生聊天，观察器因旧报价结构导致报价显示失败。两次均无供应商生成。随后在同一已答聊天补充要用的中文标题和副题并重取价。 [复开预检](restore-preflight.png) · [阶段与实答](ACTUAL-RUN.json) |
| 报价和开始 | 可见一张 16:9 2K 封面、9 积分。一次确认后实际提交一次 GPT Image 2.6 Flare，始终无参考图上传。 [原生报价卡](quote.png) · [供应商回执、确认和校验](ACTUAL-RUN.json) |
| 费用 | WaveSpeed 钱包实扣 US$0.09。DeepSeek 三阶段 13 次请求按官方返回用量折算 US$0.007524168，合计 US$0.097524168，本用例上限 US$0.35。 [模型用量](DEEPSEEK-METER.json) |

验收覆盖真实交付与画布核对，实际同聊流程含一次补充文案。章节和参数对比不在这次批准的交付范围。 [回放脚本](reproduction/) · [预检结果](preflight.xml) · [完整性校验](SHA256SUMS)

## 独立审图和发布门禁

2048×1152 成品通过独立审图；480×270 仍可读全「AURA·K」和「新品发布会」。右侧为宽圆角格栅音箱，左侧 Lovart 是圆形单元的纤细立柱；未提供产品参考图，两者是不同产品概念。两边的深蓝与钴蓝可比较。右侧音箱的暗部在降亮预览中层次减弱，现场投影未实测。 [独立审图](REVIEW.md) · [缩图与降亮检查](cover-size-check.png)

官方 Ubuntu 原版门禁同时跑 PR 精确提交及固定主干 9db92755。两边 TypeScript 和构建通过，退出码均为 1。主干 UNIT 6516/6547、候选 6579/6610，各跳过 26；E2E 两边均 202/214。失败用例名与参数完全相同，共 5 UNIT 和 12 E2E。三条技能广场参数用例的首条错误有差异，主干在 Style Transfer 的素材占位断言失败，候选在 Poster Differentiated Compiler 封面定位超时。完整门禁尚未通过，同提交正式签收待办。 [Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47675219185) · [逐用例分类](hosted/results.json)
