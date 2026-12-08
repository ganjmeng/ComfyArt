# #911 稚拙手绘插画「今日续命」待冻结同案

远端主干 `9db927553255a86a232e4efd698da977db7cac9e` 的 `naive-illustration` 交付巨物与小人物互动的一张插画。默认 1:1／1024×1024，素材习作色路有「黑白线稿」「实物互动」。广场 Try 开既有对话框，用户填「补充描述」再进入带技能 chip 的 Composer。输入栏另有「上传文件」，两个字段均可选。默认流没有独立样式选择器，本案由原文明确黑白线稿。当前工具用既有 Auto 路由，模型由规范化提示和实际注册表确定。 [技能条目](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/src/skills.ts#L718-L722) · [既有对话框](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/src/ui/SkillRunDialog.tsx) · [交付契约](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/bot/skill_output.py#L148-L159)

## 近缘记录与本案入口

| Lovart 路径 | 已归档约束 | 对本案的用途 |
| --- | --- | --- |
| `2teb665h9szk` 稚拙风日常小画 | 可以从纯文本生活小事构思并生成黑线白底、顶部手写短句的插画。封面 PNG 为 1536×2048，历史提示未规定输出必须竖版。 | 优先复核现行详情。明示接受方形、一张、同一句话和巨物与小人完整构图，才进入同案。附送在聊天里的构思和描述如实归档。 [历史原卡入口](https://www.lovart.ai/skills/2teb665h9szk) |
| `2qapfgd34fsw` Naive Editorial Character Generator | 2026-12-07 观察显示作者 graphic design park、四例、白底全身职业角色、参考定风格、纯黑轮廓与淡干蜡笔填充。 | 旧展陈的画风来源，项目沿用角色图库出处。 [身份核查](https://github.com/ganjmeng/ComfyArt/blob/88237e6bde8418712ef8e83b720c899bd3b0e110/lovart-raw/2026-11-05/INDEX.md#no-ai-match--source-comfyart-3) · [展陈映射](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/docs/design/636/78/NOTES.md#L23-L36) |
| `2p6591rc42yo`、`2p5a4hjd54ow` 微缩美食互动海报 | 写实食品主体、绘制的小人、3:4 和双语海报文案。 | 用于反查同词误匹配。 [近缘一](https://www.lovart.ai/skills/2p6591rc42yo) · [近缘二](https://www.lovart.ai/skills/2p5a4hjd54ow) |

被冻结的 671 张卡中，具备巨物、小人与插画指示的美食近缘仍受食品摄影/双语海报约束。「稚拙风日常小画」覆盖本案黑白叙事的最小交集。后续若当前入口强制竖幅、照片或多图，应保留该停点。另用 Lovart 通用 Agent 跑同案时，发布时标注「通用 Agent 创意对照」。精确对应技能身份继续待证。 [2026-11-05 冻结 Feed](https://github.com/ganjmeng/ComfyArt/blob/88237e6bde8418712ef8e83b720c899bd3b0e110/lovart-raw/2026-11-05/feed-list.json)

ComfyArt 曾以「巨大咖啡杯／上班族搬方糖／今日续命」冒烟，原要求是 1024×1360。旧技能 ID 首次读取失败，后来加载成功但未注册的模型被拒，操作者取消备用模型，留下零图片任务和零成片。本案复用题意与文案，画幅主动按当前默认改为方形。#994 的竖版与参考图走已有替身回测。#673 重绘账单是 C 组展陈总账，相关图片保持历史来源。 [旧回合](https://github.com/ganjmeng/ComfyArt/blob/66611e19f8a3a6af69cae7c035a62afcbc802652/docs/qa/673-smoke/live1/chat_naive.json) · [技能识别 #733](https://github.com/ganjmeng/ComfyArt/issues/733) · [比例替身回执 #994](https://github.com/ganjmeng/ComfyArt/blob/88237e6bde8418712ef8e83b720c899bd3b0e110/994/6b31b42bb9c32f3fecf1bebfd94e44b5de60fdcc/raw/naive-illustration-9x16-en-fixed.json) · [展陈账单](https://github.com/ganjmeng/ComfyArt/blob/4451587222727a03fa603027215bb832705e3f5b/docs/design/673/batch/REPORT.md)

## 双侧原文与答项

> 帮我画一张 1:1 方形的稚拙手绘黑白线稿。一只巨大的咖啡杯放在桌面上，旁边一个小小的上班族双手搬着一块方糖，准备走向杯子。咖啡杯和小人全身都完整入画，杯子的高度至少是小人的三倍，白底留白，线条简练、有手绘感。画面上方只留一句小手写「今日续命」。从描述直接出一张。我没有参考图。先给这张图的生成报价，等我确认后再开始生成。

| 若实际问到 | 两边相同答复 |
| --- | --- |
| 画幅和交付 | 1:1 方形，从文字描述完成一张终稿。 |
| 画风 | 黑白线稿，白底留白，线条简练。 |
| 主体和动作 | 完整大杯和全身小人，小人双手搬一块方糖走向杯子，杯高至少是小人的三倍。 |
| 文案 | 顶部只写「今日续命」，小号手写。 |
| 参考 | 本次无参考图。 |
| 付费 | 先看这张图的报价，确认后只生成一张。 |

这些是语义答项。回放收集产品实际显示的题干、答项 ID、预选状态与提交回执。完整 brief 可直接进入报价，问卡出现时按实际问题回答。右侧保留对话框字段值与初始草稿。共享 `skillRunParams` 会在描述前写入「补充描述: 」。发送前把草稿编辑成完整冻结原文，保留技能 chip。按实际发送体的 SHA 与 Lovart 发送原文比对。 [可直接粘贴的原文](brief.zh.txt) · [机器规格](candidate.json)

## 阶段和回测

1. **核实入口。** 截两边技能名称、标题与用例范围。Lovart 历史入口仅预备，发送规划文本前也需明确该次授权，因为首回合可能已产生积分。右侧用广场 Try，捕获真实表单、空参考与发送体。
2. **核价并取消。** 先走右侧本机原生一次单图报价和 Cancel。候选仍在旧的 typed 默认契约，不能只依赖通用扣费阈值来保证本案先确认。复用 Agent 的 `quote_plan`、原生报价卡和现成供应商护栏，只放行目录、价格和余额。确认画幅、数量及模型来自同一归一化提交体。取消必须匹配本卡 ask ID，返回 202、零上传、零生成、空画布和余额差零。
3. **实付一张。** 用独立批准的新报价。Start 后对同模型、同参数核价，匹配后留耐久 attempt/accepted，生成一次。若平台已自动扣费、报价和提交不一致、或已受理却超时，立即留回执和任务，按该任务查询，停止追加生成。
4. **落板审图。** 按原件逐字节 SHA、真实像素、唯一任务、净扣费用及保存恢复证据复核。咖啡杯和小人完整，杯高实测至少三倍，方糖与两手真实接触，黑白线的留白和缩略可读性自然，四字正确，单张落板。若双方图幅不同，按实际原件记录尺寸并退回严格对照。
5. **回放与发布。** 现有浏览器回放工具可用真实归档 PNG 作为本机固定响应，需要分离首次生成回执与回放的零费用证据。复测 9:16 参考上传、原件待续时刷新、Cancel、已确认任务重复请求和 PNG 误读保护。已有 C5 配置、显式比例和默认比例 20 项在精确主干下通过，范围覆盖产品静态契约和共享比例逻辑。 [测试 XML](smoke-exact-main.xml)

在 #911 子工单跟踪，关联 #733 和 #994 的历史修复。真实双侧拿到后，在 `review-assets/qa/naive-illustration-jin-ri-xu-ming/` 固定两侧原件、画布、报价、费用、来源与答项记录。Issue 和 PR 描述直接嵌入同阶段左右对照图与画布截图，用提交固定的 raw 链接。完成原件和回放字段校验后再加 `qa/911-visual-cases/CASES.json`，并在 `coverage.json` 记录身份核验、双侧真实审图及角色签收。按现有 #78 的 Product/Design、QA、EL 和精确 Gate 评审后合并。 [冻结回测入口](https://github.com/ganjmeng/ComfyArt/blob/37d2db64646d0efa959e80641d293d3f10bb52e1/qa/911-visual-cases/README.md)

## ComfyArt 官方核价回执

精确主干独立 Chromium 走过 Try、补充描述、带技能 chip 的 Composer。浏览器发送正文与冻结原文逐字相同，现行对话框自动随消息附内部黑白 `line` 预设。产品准备的是一张、1:1／1024×1024、零参考。同一 provider 预算由 Midjourney 的 1:1 档报价，实际出图尺寸待获得原件后测量。 [规范回执](receipt.json)

隔离测试 profile 通过产品已有确认设置用 0 积分确认线。WaveSpeed 唯一只读报价 HTTP 200，US$0.10，原生卡显示 10 积分。点击原生「取消」返回 HTTP 202，终止码 `user_stop:quote_declined`。零 Start、零上传、零生图任务、零外部 LLM 请求，画布保持空白。共享余额窗口观测差为 US$0.00000，窗口同时允许其他项目操作，账务归因采用本案写入护栏与任务计数。 [供应商只读账本](official/supplier-ledger.jsonl) · [官方浏览器 XML](official/browser.xml)

![原生技能对话框与完整原文](official/01-original-skill-dialog.png)

![同一设置的本机回放显示技能 chip 和发送前原文](guarded/02-same-physical-composer.png)

![明确原文、官方核价和空画布](official/04-native-quote-and-clear-canvas.png)

![原生取消与空画布](official/05-native-cancel-empty-canvas.png)

默认 50 积分确认线的本机负对照保留同一句「等我确认后再开始生成」。相同 US$0.10 返回 `{"ok":true,"start":true}`，没有用户确认卡。该负对照继续停在本机，供应商任务为零。默认付费确认保留在 HOLD。 [Stock 反例回执](stock/evidence.json) · [Stock 浏览器 XML](stock/browser.xml)

![默认阈值在同一份原文下无确认卡](stock/03-stock-no-confirm-card.png)

`quote_plan` 的公开参数只有 `steps`。共享 `_quote_steps(..., force_confirm=True)` 与 `build_quote` 已能强制原生确认，`_confirm_plan` 会把运行存为 `awaiting_confirm`，用户答 Start 后得到 `confirmation_id`。`PlanGate` 绑定规范化参数与原始调用键，持久尝试账本在派发前占位并能复用已确认回执。后续将可信当前用户回合的明确确认意图接到已有服务端 `force_confirm`，覆盖单图隐式报价与显式报价计划。 [工具契约](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/bot/local_llm.py#L1210-L1246) · [确认及检查点](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/bot/local_llm.py#L2643-L2698) · [共享报价阈值](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/bot/plan_quote.py#L782-L792)

## Midjourney 唯一真实提交

同一精确主干、同原文、黑白 `line` 预设、零参考、目标一张方图。新的原生卡核价 US$0.10，人工核对后只批准一次。Start 后同模型和 1:1 档再次核价 US$0.10，随后只提交一次。持久派发标记和受理标记均已写入。 [原生与供应商回执](midjourney-attempt/receipt.json)

WaveSpeed 任务 `590fb03297d74cbf9efe37ed80322981` 通过只读 GET 查到终态 `failed`，供应商回复上游服务未能完成，输出数为 0。原生应用同一任务记 failed、零落图，独占钱包前后差 US$0.00000。初始与事后核价是询价，真实扣费为零。该任务没有再次提交。 [同任务对账](midjourney-attempt/same-task-reconciliation.json) · [耐久受理记录](midjourney-attempt/naive-single-start-9db92755.accepted.json) · [真实原生失败 XML](midjourney-attempt/browser.xml)

![唯一实际 Start 前的右侧确认卡](midjourney-attempt/02-native-reviewed-quote.png)

![供应商失败后尚无成片的画布](midjourney-attempt/03-native-failed-empty-canvas.png)

本机防护回放完成了一次匹配核价、一次模拟派发与合成 PNG 原字节上板。真实付费视效还缺右侧原件和适用的 Lovart 同案，本项仍为 HOLD。 [单次回环技术控制](midjourney-attempt/dry/browser.xml)

## 同简报的具名 Flare 真图

第一条原生消息完整保留冻结原文和现有 `line` 预设。跳过模型问卡后，初轮原生自检停在 `stuck:self_check_failed`，这一轮价格请求与生成提交均为零。第二条单独在原生 Composer 指名 GPT Image 2.6 Flare、1K／1:1，并重申等报价确认后生成。各回合的规划器由本机脚本驱动，真实产品执行了原生 UI、报价规则、Agent 工具和 MCP 落图。外部 LLM 无调用及扣费。 [两回合回执](flare/paid/evidence.json)

具名 Flare 先以官方 US$0.045 核价并原生取消。独立单图回环验证了后续单次批准、同体复价、耐久派发和原字节落板。新的实付卡再按 US$0.045 确认，Start 后同模型同 1K／1:1 参数复价仍为 US$0.045。仅提交一条任务 `888a300eb10f4afdb7058efa3213c619`，零参考上传。独占钱包净扣 US$0.045；正式具名回合 Done、原生一张落板、Browser 1/1。供应商原始 PNG 为 1024×1024，落板下载逐字节一致。 [官方 Cancel](flare/official/evidence.json) · [实付规范回执](flare/paid/receipt.json) · [本机单图验证](flare/paid/dry/browser.xml) · [实付运行 XML](flare/paid/browser.xml) · [字段映射](flare/paid/right-freeze-field-map.json)

![具名 Flare 只读官方报价](flare/official/04-flare-quote-and-canvas.png)

![具名 Flare 真图落在原生画布](flare/paid/05-flare-one-output.png)

![具名 Flare 的真实供应商 PNG 原件](flare/paid/supplier-original.png)

右图严格 **HOLD**。白底黑线、完整杯与人物、搬糖动作、四字「今日续命」和 1024×1024 方幅均能读出。图中一只手清晰，另一只被糖块遮住。以原始 PNG 灰度小于 75 的画笔墨迹测量，咖啡杯纵向 388 像素，小人 193 像素，杯高约 2.01 倍，低于原文至少三倍。桌面表现为接触笔迹。适用的 Lovart 同案原件仍待核实，因此这里保留为真实右侧审图，不计作已对齐的双侧用例。 [审图量测](flare/paid/visual-review.json)

右侧实付 Flare PNG 已在精确主干执行过独立 Chromium 零费回放。回环先核对原件及收据 SHA，再走同一具名批准和应用原样落板。PNG 下载逐字节一致。归档保持同样的首条问询自检停点与第二条原生 Done。 [真实右图零费回放 JSON](flare/right-replay/evidence.json) · [回放 XML](flare/right-replay/browser.xml)
