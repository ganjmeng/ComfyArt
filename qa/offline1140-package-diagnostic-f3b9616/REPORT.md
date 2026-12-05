# #1138 / #1140 动态海报整包报价复核

**当前 PR 需要恢复一次确认覆盖静帧和短循环的交付契约。** 本轮只读源码、跑精确提交的离线探针，并做虚拟合并。真实供应商调用与费用均为零。

## 任务和左侧证据

#1138 的「桐灯 TONG」固定 brief 要求一轮零预选问询，确认构图、动效、画幅和循环时长；提交后出现一张覆盖整包的报价卡。按 Start 后先交 1 张 `3:4` 静帧，再用该落图和已确认参考交 1 条短、无声、无缝的循环。整个流程只确认一次费用。Design 和 Product 在 `7b1bc891b78b9a92d7bd10e4ba35c6b13261c299` 签的是静态合同。 [Issue #1138](https://github.com/ganjmeng/ComfyArt/issues/1138) · [Design](https://github.com/ganjmeng/ComfyArt/pull/1140#issuecomment-7403560764) · [Product](https://github.com/ganjmeng/ComfyArt/pull/1140#issuecomment-7403568940)

Lovart 左侧问询截图已固定。它自动生成并扣 15 分，留下 `1536×2048` 静帧，随后展示 `Continue + 126/video`。该视频报价未确认，左侧没有 MP4。原静帧保留作画风和版式对照。 [问询截图 · 4d91c0f](https://raw.githubusercontent.com/ganjmeng/ComfyArt/4d91c0f200bd4b2e50d057f57942ac849da4706f/911/lovart-ai/animated-poster/03-turn1-top.png) · [静帧与报价截图 · d99f4ac](https://raw.githubusercontent.com/ganjmeng/ComfyArt/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [静帧原图 · d99f4ac](https://raw.githubusercontent.com/ganjmeng/ComfyArt/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png)

## 当前行为和可复现缺口

| 精确提交 | 技能契约和离线结果 |
| --- | --- |
| `f3b96164d4326273def0b5ccff9d3e109eab51ac`（#1140） | 当前指令省略首轮时长、首卡只报静帧，落图后再问用户是否继续，继续后单报循环。`dbef98e` 引入分段，当前的 10 项技能测试通过，其中两项明确要求分段。 |
| `7b1bc891b78b9a92d7bd10e4ba35c6b13261c299`（静态签） | 技能指令要求一轮问询和同卡报价。7 项技能测试通过。动态探针仍复现真实落图无法匹配报价内前置图位。 |
| `ede08248c3f88365977324b5c628da123011c10f`（本地共享集成） | 未引入 #1140 技能配置。共享本地 dispatcher 仍复现落图拒绝。直接调用 ACP 适配器 `McpImageRun.quote` 时，同一两行包在报价前被拒绝，定价调用和用量记录均为 0。 |

探针直接运行三个精确提交的 `LocalLlmProvider._dispatch_tools`，用离线假价格、假 Start 和合成的落图回执隔离供应商和浏览器。每次都出现同一张两行模拟报价卡（静帧 2 分，短循环 8 分，合计 10 分），且 Start 前零提交。Start 后只有 `generate_image` 进入 mock，`wait_generation` 返回成功落图 `shape:synthetic-placed-still`，再用该图调用 `animate_image` 被 `_PLAN_REFUSE` 拒绝。用例模拟共享运行时缺口，独立于当前 f3 技能的两卡指令。旧两头还把拒绝计为 `动态图片` 已完成，`ede0824` 已排除该误计。完整 JSONL、复现脚本和两份 pytest 输出随报告附上。 [分段提交](https://github.com/ganjmeng/ComfyArt/commit/dbef98e) · [f3 技能指令](https://github.com/ganjmeng/ComfyArt/blob/f3b96164d4326273def0b5ccff9d3e109eab51ac/src/skills.ts#L835) · [f3 问询测试](https://github.com/ganjmeng/ComfyArt/blob/f3b96164d4326273def0b5ccff9d3e109eab51ac/tests/test_animated_poster_911.py#L139) · [7b 整包测试](https://github.com/ganjmeng/ComfyArt/blob/7b1bc891b78b9a92d7bd10e4ba35c6b13261c299/tests/test_animated_poster_911.py#L260)

另一个独立边界在发视频命令时。工具 schema 只接收 `id`、`prompt`、`loop`，发到浏览器后实际请求仍固定 `duration: 3`，所以问询中的 5 秒即使能进入报价计划也无法贯穿提交。现有循环逻辑已经能复用同一张首尾图，浏览器动效命令目前只传主图，工具参数中的额外参考图还未传给 action。工具说明、价格输入和浏览器提交还要统一视频格式及静音约束。 [工具 schema](https://github.com/ganjmeng/ComfyArt/blob/f3b96164d4326273def0b5ccff9d3e109eab51ac/api/mcp_tools/canvas.py#L996) · [浏览器命令](https://github.com/ganjmeng/ComfyArt/blob/f3b96164d4326273def0b5ccff9d3e109eab51ac/src/botCommands.ts#L329) · [浏览器实际请求](https://github.com/ganjmeng/ComfyArt/blob/f3b96164d4326273def0b5ccff9d3e109eab51ac/src/actions.ts#L86)

## 共享实现边界

1. **报价与结构化技能数据。** 在已有 `quote_plan` 行 schema 增加可选前置输出引用。报价阶段的逻辑行 ID 供 Agent 引用，批准后由服务端用 `confirmation_id + 行序号` 建立唯一执行身份。依赖只可指向同包中更早、能产出所需媒体的已报价行，并只能用于对应工具声明的参数槽，例如 `animate_image.id`。报价前校验重复 ID、前向或跨包引用、未知金额及不支持的媒体参数；报价和执行共享规范化的路由、时长、画幅、循环、静音和用户参考。`animated-poster` 只声明一张图和一条后继视频的包约束，保留 f3 已细化的构图选项、开放答项和画幅语义。
2. **绑定、门禁及重放。** 从真实提交回执保存行与 job 的对应关系；只接受同一 chat/run/project 下该 `job_id` 成功且已落图的可信等待结果，持久化 job 与精确画布 shape 的绑定。`generation_bind` 已提供 job/shape 字段，按 prompt、顺序或模型提交的任意 shape 猜测只能做显示辅助。复用 `plan_quote.canon_key`、`_PlanGate` 和 `agent_loop.paid_gate`，只解析被批准的依赖槽，其余参数保持精确匹配。现有 `paid_key` 依赖 LLM 调用 ID，包内付费行还需要服务端行身份和一次性配额，确保相同视频以新调用 ID 重发也不会重复预约、扣费或提交。保留旧检查点和包装技能已有锚点路径。
3. **浏览器与宿主。** 让共享动效工具的选项贯穿报价、浏览器命令及供应商输入。普通动效入口在省略时长时保持 3 秒默认值。对不支持时长、比例或可验证静音的路由先拒绝报价或在首轮询问。复用视频能力及首尾帧，不复制技能专用提交代码。`api/mcp.py` 和 ACP 运行时当前只管理 `generate_image`，混合包应使用同一配额和依赖门禁；宿主缺能力时在开卡前明确返回不可用。
4. **复测。** 用实际共用 dispatcher、ACP 与 Chromium 本机 harness 先验证一次 Start 后静帧先落、视频只发一次、同一首尾图与原参考、画面时长与静音正确。取消、错图、错时长、价格变化、未落图、重复行以及中断恢复都需要覆盖，并核对提交数、回执和账务。固定 brief 的真实候选截图、静帧原图和无声短循环仍待后续验收。

## 分支同步

以 `84de8f33d89` 为共同基，`git merge-tree --write-tree --name-only --merge-base=84de8f33d89` 在两份虚拟合并中都退出 1。合 `9db9275` 先遇到 `dist/index.html` 及四个构建产物的重命名碰撞。合共享集成 `ede0824` 时还在 8 个技能/模板测试冲突。`src/skills.ts` 与 `bot/skill_output.py` 可自动合并，仍需确认合同语义和配套断言。分支同步后从源码重建 `dist`，重跑门禁，并按新提交复核签署。两份冲突原始输出随附。
