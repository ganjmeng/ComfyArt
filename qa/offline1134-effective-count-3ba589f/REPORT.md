# #42 AURA·K 报价归一后的收口复验

修复候选 `3ba589f0e6eb751a27ac69aeb6488b2be173e2ae`，源码树 `2e15e832004175254e7a9bbd497708c3d23fb163`。本次继续使用原 `d146b0d` 的前端构建树 `fae6fa0916eb446d2f0a700996c68e1d59e00cae`。真实 Chromium 回放保持相同 AURA·K brief、Lovart 四个答案、同一校准图片和同一测试异常计划。模型和供应商接口均为本机夹具，真实费用为零。 [Issue #1133](https://github.com/ganjmeng/ComfyArt/issues/1133) · [冻结 Lovart 答案](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/notes.txt)

| 观察 | 修复前 `d146b0d` | 修复后 `3ba589f` |
| --- | --- | --- |
| 脚本模型提案 | 三张、3:4 | 三张、3:4 |
| 确认前与实际提交 | 一张封面报价。确认前零生成，之后一次 16:9 / 2k 提交，一张 2048×1152 画布图 | 同样一次确认和一次生成。确认回执明确 `approved_units_by_tool.generate_image=1` |
| 最终自检 | 期待 3，生成 1，上画布 1，缺 2，`stuck:self_check_failed` | 期待 1，生成 1，上画布 1，缺 0，`done` |
| 模型回合 | 画布已完成后又发一次补救请求，总计 7 次 | 作答后总计 6 次，交付后零补救模型请求 |

现有左侧历史素材是 1536×2048 声学柱主图，历史封面搭建停在 Agent Plus，历史消耗 15 积分。右侧此次只有模拟报价和尺寸校准图。生产封面画质、排版与真实费用仍待验收。 [左侧历史画布](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/06-turn2-canvas.png) · [修复前暂停画布](before-d146-canvas.png) · [修复后收口画布](mock-canvas.png)

[零预选问询](question.png) · [风格与配色答案](answers-style-palette.png) · [单页与参数答案](answers-pages-data.png) · [单张报价](quote.png) · [修复前原始请求](before-d146-evidence.json) · [修复后原始请求](evidence.json) · [Chromium 运行日志](browser.log) · [JUnit](browser.xml)

Chromium 复验 1 项通过，6.29 秒。 [回放脚本](test_aura_exact_choices.py)
