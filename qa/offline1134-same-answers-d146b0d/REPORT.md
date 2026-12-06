# #42 AURA·K 同输入同选择验收

两条 Chromium 回放使用 PR #1134 的精确提交 `d146b0dbbbc9ae87cce3e7a3fcc5eeeba3024797`，源码树 `5d57ad293b039c0da76420e4b0ff0055fe55f65d`，构建树 `fae6fa0916eb446d2f0a700996c68e1d59e00cae`。运行应用的真实入口、共享问询、报价、后端和画布。大模型回复及供应商结果来自本机夹具，真实费用为零。 [Issue #1133](https://github.com/ganjmeng/ComfyArt/issues/1133) · [PR #1134](https://github.com/ganjmeng/ComfyArt/pull/1134)

| 环节 | Lovart 冻结证据 | ComfyArt 同输入回放 |
| --- | --- | --- |
| 问询和选择 | 原 16:9 无图 brief 后，一轮四题、零预选，均支持自填。风格的 Neo Editorial Studio 备有推荐标签。实际选择为该风格、午夜深蓝 + 钴蓝、自填仅先出一张 16:9 封面、合理占位参数。 [零预选上半](https://github.com/ganjmeng/ComfyArt/blob/f136e35eaacb5996998c6a62555d2d5cd39adb08/911/lovart-ai/ppt-visual/03-turn1-top.png) · [零预选下半](https://github.com/ganjmeng/ComfyArt/blob/f136e35eaacb5996998c6a62555d2d5cd39adb08/911/lovart-ai/ppt-visual/04-turn1-bottom.png) · [冻结选项及费用](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/notes.txt) | 逐字同 brief，四题无预选，均可自填。Neo Editorial Studio 走自定义，符合我方签署的无推荐标记契约。配色、单页自填及占位数据答案逐字匹配。 [问询](question.png) · [风格和配色](answers-style-palette.png) · [页数和数据](answers-pages-data.png) · [实际回答 POST](evidence.json) |
| 同选择正常收口 | Lovart 从 745 积分开始，完成问询余额仍为 745。历史第二轮一次提交后余额 730，得到一张 1536×2048 的竖幅声学柱主图，封面 HTML 在 Code ready / Agent Plus 入口停止。 [历史画布](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/06-turn2-canvas.png) · [搭建停止](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/08-turn2-chat-bottom.png) · [历史原图](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/originals/turn2-01.png) | 一张 9 模拟积分报价。用户答题前零询价、零生成，确认前零生成。Start HTTP 202 后只提交一次 16:9 / 2k。2304×1300 校准图通过共享裁切成为 2048×1152，实际画布一图，`turn_done/run` 都为 `done`，自检需要 1、已交付 1、缺 0。 [报价](quote.png) · [收口画布](mock-canvas.png) · [请求、归一参数及最终状态](evidence.json) |

## 三张计划压力回放

保持同一 brief 和四个答案，让脚本大模型提出三张 3:4。共享报价和供应商请求归一为一张 16:9，画布仅落一张 2048×1152。最终自检仍按三张计算，记录需要 3、生成 1、上画布 1、缺 2，又调用一次模拟模型，随后以 `stuck:self_check_failed` 暂停。供应商生成次数始终为 1。 [实际暂停画布](adversarial/mock-canvas.png) · [原始请求及状态](adversarial/evidence.json) · [压力回放日志](adversarial/browser.log)

旧 `36eabc3` 回放使用同一 brief，风格实际是科技极简，页数选择为 4–6 页，也用了三张 3:4 的测试计划。旧截图已经显示自检缺两张，其下红字来自当时脚本在额外模型回合抛的断言。本报告的压力回放给该回合提供普通回复，保留了产品本身的暂停与额外模型调用，可独立复现。 [旧报告](https://github.com/ganjmeng/ComfyArt/blob/36eabc3b974210dab9f54949fc9f362839b22826/qa/offline1134-main-d146b0d/REVIEW.md) · [旧截图](https://github.com/ganjmeng/ComfyArt/blob/36eabc3b974210dab9f54949fc9f362839b22826/qa/offline1134-main-d146b0d/mock-canvas.png)

## 证据范围与签署

Lovart 真实原图仅支持声学柱的站立形态、朝向、轮廓和午夜钴蓝等视觉锚定。冻结记录包含真实积分变化和停止入口。ComfyArt 目前验证的是入口、路由、问询、实际确认、交付像素、画布和运行终态。右侧图是校准夹具，真实生成还需检查 16:9 投影画布、编辑栅格、产品形体、留白、AURA·K 与新品发布会文字准确性、对比页占位未提前出现、无乱码或水印。现有 Lovart 335×448 回看 JPEG 是页面预览截图，真实原图以归档 1536×2048 PNG 为准。现行 ComfyArt 通用报价与画布会显示模型短名，问题和模拟生成提示符合实际记录。 [左原图](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/originals/turn2-01.png) · [同选择右侧请求](evidence.json)

旧产品、设计静态签字和 EL 原门禁仅绑定 `dae921c4`。当前提交有 1277 项定向回归和 `provider-settings` Actions 成功，正式 GitHub review 列表为空。真实视觉和当前候选的项目签署待完成。先前 (96d3fae4) 付费失败运行的是旧规则下的 3:4 产品图。历史 Lovart 15 积分与右侧模拟报价 9 积分分别呈现，当前没有新费用。 [产品旧签](https://github.com/ganjmeng/ComfyArt/pull/1134#issuecomment-7403564654) · [设计旧签](https://github.com/ganjmeng/ComfyArt/pull/1134#issuecomment-7403559739) · [EL 旧门禁](https://github.com/ganjmeng/ComfyArt/pull/1134#issuecomment-7403483247) · [当前 Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47567596123) · [旧 3:4 付费读图](https://github.com/ganjmeng/ComfyArt/blob/ca02acf056cad7c47ea6f665f675c017cd0c1bfa/qa/pr1134-96d3fae4/08-lr-compare.png)

正常回放 1 项通过，6.68 秒。压力回放 1 项通过，6.29 秒，断言的结果为已知产品暂停。 [正常日志](browser.log) · [正常 JUnit](browser.xml) · [压力 JUnit](adversarial/browser.xml)
