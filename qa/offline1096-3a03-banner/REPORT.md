# #1095 晨屿咖啡横幅 · #1096 本机 Chromium 验收

候选 `3a03eb76bf77f079939c1813f14947576d9a0689`，整树 `6f16bfa2d29c838c8f91f07ca611cbc2cd8a162b`，打包树 `beca1a027a80cf6b81d67917345eb996fc0692bc`。真实 Chromium 使用产品的技能入口、问询、费用确认、HTTP MCP 和画布。上游 LLM 与图像供应商为本机替身，实际费用为零。 本次重跑覆盖规范阶段与同项负例。HTTP Continue 由独立验收执行。

| 路径 | 观察结果 | 原始证据 |
| --- | --- | --- |
| 冻结对照 A/C/A | 一张三题零预选卡。选择官网首页 Hero 宽屏、只用品牌名字文、CTA「立即尝鲜」。确认概念板之前零生成，之后生成一张 2:3 的 1366×2048 场景方向板。四个方向选项显示同一实际板图，零预选。在方向卡停手，无第二报价或生成。 | [报价](frozen/02-quote-1.png) · [方向卡与画布](frozen/03-board-direction-pending.png) · [请求](frozen/evidence.json) |
| 额外模拟选择方向 A | 先完成相同概念板。在独立终稿计划项中再报价、再确认。开两张卡时累计生成提交数分别为 0、1，结束时为 2。终稿用实际落图的方案板 shape 和 `ref_modes=[content]`，逐字节比对上传与板原件。终稿为 21:9、2048×878。 | [终稿报价](final/02-quote-2.png) · [两张画布](final/04-synthetic-final.png) · [请求与原件哈希](final/evidence.json) |
| 模型错误提出 16:9 终稿 | 用户补写「终稿成品请用 21:9」，脚本只询问尚未指定的品牌名字文和 CTA。阶段 1 概念板的实际报价、生成和原件保持 2:3、1366×2048。阶段 2 的模型同时对报价和生成传入 16:9；服务端以用户的 21:9 报价。独立确认后，HTTP MCP 和浏览器请求采用 2048×878，实际图片编辑提交 21:9 并引用已落画布的概念板。原件下载确认 2048×878。 | [确认前](final-conflict/02-final-before-start.png) · [实际终态画布](final-conflict/04-synthetic-final.png) · [比例和引用原始回执](final-conflict/evidence.json) |
| 继续沿用同一计划项 | 已选 A，第二次 Start 的 HTTP 响应 202。生成工具随后返回限额错误，应用账务记为失败且金额为零。运行暂停，只有概念板实际提交过一次。独立活跃计划项用例的全局计数仍为一。 | [暂停与保留的板](same-item/04-same-item-stopped.png) · [拒绝与账务](same-item/evidence.json) |

Lovart 冻结左侧在方向卡停止。板原件同属 2:3，尺寸 1344×2016，SHA-256 `43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035`。该档无 Turn 3，右侧模拟终稿只用于核对续接。右侧图明确印有 MOCK 标记。版式、字形、CTA 可读性和跨端裁切安全区仍需实图验收。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/04-turn1-result.png) · [Lovart 画布与方向卡](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/07-turn2-canvas-overview.png) · [Lovart 板原件](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/originals/turn2-01.png)

两个阶段的 `quote_plan` 与 `generate_image` 均显式传同一阶段编号，概念板用 `stage=1`，终稿用 `stage=2`。冻结对照与继续方向 A 用例均保留 A/C/A 原选项。

本机实测的板原件 SHA-256 为 `bcbe59e8d99bbaaee551b09d4cb0c0c231a4860131408e7a4cc94b146adc8c6c`；模拟终稿为 `79d43eb7341b9e27abe75cd6e0187417f38043a4600fe656a0712bec0d80441e`。证据保留了服务器交付的原件像素与真实 Web 请求。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/new-results
```

[机器摘要](SUMMARY.json) · [冻结 JUnit](frozen/browser.xml) · [模拟终稿 JUnit](final/browser.xml) · [错提比例 JUnit](final-conflict/browser.xml) · [复用计划项 JUnit](same-item/browser.xml) · [凭据扫描](SANITIZATION.txt) · [校验清单](SHA256SUMS)

## 独立恢复复验

用真实 HTTP `/send` 发第二阶段报价并通过 Start 保存批准。运行中断后，不另外发送文字，调用真实 HTTP `/continue`。同一运行在本机供应商仅提交一次已批准的 21:9、2048×878，并只传入已批准的板图内容引用。改板图或旧库缺少已保存的用户原文时，保持零提交和零付费使用。上一中间候选的同图与缺原文用例均曾误提交 16:9，本轮用同一 fixture 验证修复。 [真实 HTTP 恢复 A/B](resume/REPORT.md) · [原版门禁矩阵](https://github.com/ganjmeng/ComfyArt/actions/runs/47612692929)

1052 条定向测试通过、1 条跳过。TypeScript 及两份独立构建对照通过。额外执行的 #982 历史全文件里五条无关用例，在裸主干与早期合并候选出现同名失败。它们在原版门禁筛选外，相关替换的 Product Website 测试单独保留。 [定向 JUnit](related-tests/candidate-3a03-stage.xml) · [主干额外 #982](related-tests/main-982.xml) · [早期合并头浏览器对照](related-tests/ce2-browser.xml)
