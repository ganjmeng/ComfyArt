# #1108 人像来源和景别准入复核

候选 `e469dd63d826d86c780f192f4fca0a41c4071f64`，源码树 `cc33f3b2f86b06115488442f230905e0c0e57777`，前端树 `11af3f3bfa27b4457f790846a0789f288211695f`。探针执行真实 Local 报价准备和价格路由，再以同一输入调用绑定聊天的 Canvas 报价和 MCP 工具。测试浏览器替身只承认两张既存合成画布形状。选项 C 是现有的半身单张，结果记录实际传给浏览器接力的裁切指令。测试禁用网络，费用为零。

| 输入 | 普通 Local 报价 | 绑定聊天的 Canvas 报价 | 浏览器接力 |
| --- | --- | --- | --- |
| 原始来源，半身 | Sunburst Edit，1 个参考 | 通过 | 1 次，正确来源，半身 |
| 同画布另一张既存人像，半身 | Sunburst Edit，1 个参考 | 通过 | 1 次，替代来源，半身 |
| 明确上传情境，生成请求遗漏 refs | Seedream，0 个参考，显示报价 | missingSkillParams | 0 次 |
| C 已选半身，提交合法枚举 full | Sunburst Edit，1 个参考 | 通过 | 1 次，原始来源，全身 |

价格接口和浏览器调用使用独立替身。该记录测量真实应用报价和提交准入。人物原件回传、浏览器截图和供应商画质分别属于其它证据。 [JSON 结果](results.json) · [复现脚本](probe.py)

## 共用代码和合并边界

1. `dac5b42e75ad18ac11f09e6f9adafd39ad6f7ab1` 的 `api/bot_send.freeze_input_image_source` 和 `bot/generated_choice.restore_input_source` 已从认证 Send 捕获 chat、user、project、引用 ID、源 URL 和原始文件 SHA256。画布来源同时包含 shape 与 asset，`loose:N` 绑定同条消息的输入文件。该快照通过 `TurnRequest` 和 `RunContext` 保存到 Continue。当前的人像候选只有历史消息形状和 URL，`loose_src_map` 允许同聊天后来消息覆盖同名引用。人像应复用冻结后的描述符。
2. 共用 `ImageSourcePolicy` 当前用 `uploaded_image_deliveries` 同时表达来源约束和成品上限。人像需要把来源策略与景别数量分离，或从确认的实际景别行提供数量。旧问卡 A/B/C 合法组合分别为三张、四张和一张，另有单景别重做及背景/横版续项。优先复用现有 `SHOT_KEYS` 和实际问答/审批行。只有服务器能识别的已确认景别可约束提交。有歧义的自由输入进入澄清，避免推断一个固定成套数量。 [#1107 共用来源验证](https://github.com/ganjmeng/ComfyArt/pull/1107)
3. #1111 的显式服务器聊天上下文已经打通普通 Local 报价到 `prepare_for_quote`，可复用到本票，保留历史结构化 `missingSkillParams`。对当轮绑定源、景别范围或单行裁切身份不符的报价，在现有共用预检给出可恢复拒绝，整单在计价和确认卡之前停下。实际 MCP 按同一冻结源和获批行再次校验。报价内多景别必须单行单图且同源，每个景别有独立确认行。 #1184 `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` 补的是当前 HTTP 助手消息、live TurnGuard 与 Stop。在目前 #31 源码上它和 Draft 同时改 `api/mcp.py`、`api/mcp_tools/canvas.py`。合并时先检查 #1184 的当前轮次，再领取消耗型来源许可和付费计数。读取来源时仍要核验 chat/user/project、当前 handle 及已经取得的 lease。 [#1111](https://github.com/ganjmeng/ComfyArt/pull/1111) · [#1184](https://github.com/ganjmeng/ComfyArt/pull/1184)
4. 要宣称原图身份完整受保护，依赖共用的 `api/mcp_commands.verify_image_placement`、一次性 `issue/take_image_admission`、Canvas 来源转发和 `api/wavespeed._check_single_image_inputs/_approved_image_input`。这些层核验浏览器项目、活跃 client、shape/asset、文件 SHA，以及最终供应商上传使用的原件字节。若小切片暂未引入浏览器/供应商复核，只报告绑定的引用身份能力。#1109 `9c52425c5fb4c684f63891f1e05e7ab12049e71b` 的顶层改动是把生成的前置源从已交付计数排除，人像只依赖其父系的共用来源验证。 [#1109](https://github.com/ganjmeng/ComfyArt/pull/1109)
5. 旧 `portrait_studio_plan/done/redo/followup` 与直接 MCP 专家调用沿用各自授权入口。将来源强制条件限定在有认证冻结来源的默认工作流和持该证明的 Continue，保留既有 `base`／显式参考接口。已绑定的单张重做应复用原有 slot 和这次批准的来源，对历史无证明的数据维持既有解释。现有重做/续项会转给共享 generate_image handler，修改时核对被拒回执的文案能穿过包装层。

## 回归锚点

- 将探针的旧 A/B/C 卡范围分别跑 3/4/1 张正例，每行有正确 `shot` 与同一来源。异图、无 refs、伪造 loose、无效或重复景别、C 越界 full 分别断言 0 定价、0 开始确认及 0 浏览器提交。把一个坏引用放进多步骤第二行，确保前面的健康行也没有悄悄计价。
- 确认后替换为另一个有效形状，或保持 shape/asset 不变而变更文件字节。绑定来源的 HTTP 起始地址、消息身份和 Stop 需在准入时重检。已有原始上传和后续同名 `loose:0` 并存，Continue 以批次冻结的原图为身份。
- 确认 half 后模型改成 full，分别用受保护的普通 Local 工具入口与原生浏览器录制验证。保留旧无照片提示、模板旧入口、单张半身重做与其它技能对照。已冻结的 Lovart A/A/A 三图作为独立正例。

从候选根目录运行探针。依赖本机测试环境，命令主动移除供应商密钥。

```sh
env -u WAVESPEED_API_KEY -u REPLICATE_API_TOKEN -u DEEPSEEK_API_KEY -u KIE_API_KEY \
  GATE=1 PYTHONDONTWRITEBYTECODE=1 /workspace/.comfyart-test/bin/python \
  /workspace/scratch/comfyart-1112-source-binding/probe.py
```
