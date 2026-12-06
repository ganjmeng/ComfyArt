# #31 人像棚拍接续备忘

核对时间 2026-12-06。未修改仓库、远端状态或看板，未登录 Lovart，未调用付费服务。

## 提交与验收身份

- Issue [#1108](https://github.com/ganjmeng/ComfyArt/issues/1108) 对应 [Draft #1112](https://github.com/ganjmeng/ComfyArt/pull/1112)。当前头 `30dd4ce271608d69d685205cac591961ff12b291`，分支 `fix/1108-portrait-studio`。主干 `9db927553255a86a232e4efd698da977db7cac9e`，共同祖先 `fde8019436ea37671af4617b3c54f68997d43430`，当前 +15/-6、不可合。Draft 的两个父提交分别为 `a14b0513` 与 `fde80194`。 [当前比较](https://github.com/ganjmeng/ComfyArt/compare/9db927553255a86a232e4efd698da977db7cac9e...30dd4ce271608d69d685205cac591961ff12b291)
- `a14b0513` 曾有原版离线门禁退出 0 与产品、设计静态改签。这三份证据绑定父提交。Draft `30dd4ce2` 无正式 Reviews，也没有本轮真实出图签收。 [离线门禁](https://github.com/ganjmeng/ComfyArt/pull/1112#issuecomment-7406242752) · [产品静态](https://github.com/ganjmeng/ComfyArt/pull/1112#issuecomment-7406342654) · [设计静态](https://github.com/ganjmeng/ComfyArt/pull/1112#issuecomment-7406281316)

## 固定输入和作品

冻结输入 `person-input.png` 1776×2368 RGB PNG、1,795,055 字节，SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`。实际同输入中文包含句末全角句点，`帮我用这张照片做一组专业形象照。` 旧 Lovart 项目 `2vojdqew8ao0` 手动接入技能胶囊后发送一次。用户 A/A/A 依次选 3 张（面部特写、半身、七分身）、原有休闲造型、纯色棚拍背景。左侧一轮出三张 1536×2048，显示余额 1900→1849。笔记注明可能共享余额，不换算美元。 [原图、卡片与笔记](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio)

按画面核对，实际文件和景别顺序如下。历史笔记把文件编号当成角色顺序，#927 合图及单张核对更正了该映射。

| 景别 | Lovart 原图 | SHA-256 |
| --- | --- | --- |
| 头肩特写 | [result-03.png](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-03.png) | `1dbb47277fb23d7d4b5293e41321521f288d6ce4074fb0fee7d90d33a3dc6511` |
| 半身（大腿上缘以上） | [result-01.png](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-01.png) | `902e65f2868dd0057b15be8e3af8887974c4089cc5159dc6269bf108ab5dffe9` |
| 七分身（画面不露鞋） | [result-02.png](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio/result-02.png) | `c2e6d2f54e74c1b96fca23c4f1cad8e394411627d3fee410f43fbb22d583df23` |

三张 Lovart 成品原件有 `caBX` 块且 `<svg` 字样位于字节 305，与 #1181 已知误判条件一致。上传输入本身无该块。标准回放用三张区别明确的本机合成 PNG 固定各景别任务的身份。若叠加 #1181 回传左侧归档字节，报告写明是原图下载及落图兼容回放。 [#1181](https://github.com/ganjmeng/ComfyArt/pull/1181)

## 旧付费缺口

历史 #927 主干 `6e802bb8` 同人物照、同中文、A/A/A。三次付费预测均完成，画布可见三张。第一条确认报价带 `skill/shot`，实际提交漏掉这两项，走 Seedream edit 方图 1024×1024，画面为全身。后两张走 Sunburst edit 1664×2224。第三张露鞋，偏全身。服装、发型和暖灰棚拍方向大体接近，同向插兜动作使三张区分度不足。无头肩特写，也没有最终纯文收口。实测记录是共享余额净变动 US$0.333389，包含 LLM 和可能的并发，不填单独出图实扣。 [任务、费用、参数和已冻结证据](https://github.com/ganjmeng/ComfyArt/issues/911#issuecomment-6847216379) · [左右合图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/513feeec79bc7c8504f016e5290a37940e817c08/911/qa/927-paid-6e802bb8/927-sbs-lovart-ai-vs-ours.png)

## 复用的共享契约和浏览器入口

1. **真实入口与询问。** 走 Skills 广场 Try 进已有 composer 芯片，再从真实上传键把原人物照挂进这次 Send。没有上传时断言只提示补图，零询问卡、报价和提交。上传后以原答项确认一张三题卡，所有选项零预选，实际自由输入开启。另测已明确一个选项后只问遗漏信息。现有 `api/portrait_studio.py::normalize_card` 对识别出的 PS role 强制完整三题逐字模板，动态题干如无稳定 `ps_shots/ps_outfit/ps_scene` 又可能绕开角色消费，需要同候选实际验证；先复用 #29 的稳定角色与显式子集方案，保留旧配置与现有 `ask_user` 服务，勿新建技能专用工作流。
2. **报价与真实请求。** 走普通 `LocalLlmProvider`、HTTP MCP、共享 `quote_plan`、浏览器 Start/Cancel、正式输出等同的应用路径。不要以旧 `FakeProvider` 的整次 Send ContextVar 注入替代实际入口。可直接复用 #30 本机回放的数据录制和已验证的原生报价上下文，随后用 `api/skill_param_guard.py::preflight/prepare_for_quote` 与 `api/mcp_tools/canvas.py` 的共用选模路径。三条获批 `generate_image` 角色与传给供应商替身的裁切文本对应 `closeup`、`half`、`three_quarter`。每条一张、Sunburst edit 3:4／2K、同一真实上传来源、`content`。对比报价与执行的型号、规格、来源和任务角色，并核验三个独立 holder、任务、落图原件与终态。报价前零 POST，真实支出零。动态文案禁止把型号和费用当成用户承诺。
3. **失败和后续用现有准入。** 现行缺 `skill/shot/refs` 会走结构化 `missingSkillParams`。只校验参数存在与景别枚举；旧 `portrait_studio.lock_request` 冻结的是第一次调用里所带 refs 和 prompt，无法证明第一条所带引用来自本次真实 Send。优先沿用 #26/#27 已在隔离组合里验证的已认证上传来源，不依赖裸 `loose:0` 和模型标签。测试正确源、无源、填错仍存在的画布图、漏技能或无效/重复景别、取消后无提交、单张 redo 和刷新不重扣。既有 `api/mcp_tools/portrait.py` plan/done/redo/followup 合同留作旧客户控制，正常默认路径用共享收尾。回复的已完成景别和终态按真实落图核验；没有错误位置也没有额外问卡。
4. **现有测试入口。** `tests/test_skill_e2e_portrait_studio.py::_page` 通过 URL 直接进技能，现有问卡测试无真实上传且强制旧固定三题；其旧 dist 守卫找短提示改写后已删除的 `ps_shots`，Draft 已换成短提示标记。需保留原无照片英文/中文回归，另连接真实广场 Try＋上传。 `tests/test_skill_param_guard_e2e_956_957.py::test_fullapp_portrait_upload_card_reject_and_valid` 已覆盖真实胶囊和结构化缺参，但用 `ma_subject_691.png`，验证引用管线而非实际人像。 `tests/test_skill_e2e_portrait_studio_redo.py` 有三落图和只重做半身的景别断言，可复用断言、截图和前后图片不变检查。旧用例直接在页面注入假 `shape:psref` 并截获 `submit_command`，不会覆盖原生报价与源图身份。 `tests/test_e2e_skill_fields_687.py` 加 portrait 芯片，保留主干 interior 映射。
5. **同步陷阱。** Draft 相对共同祖先新增 `api/mcp.py::_skill_param_block` 和 `canvas._relay` 前置 `preflight`，与 #30 共享前置同一路径。共享合并时保留一次权威预检及外部工具直达兼容，别把上下层重复当作新技能分支。源码合并保留 premium-website、interior 等主干覆盖；`test_994_ratio_audit.py` 的计数断言要在循环外、`test_clothing_swap_911.py` 保留有效 digest，`test_skill_output_982.py` 按现有真值更新。五个 dist 差异文件由合并源码重建。 `api/auto_models.json` 继续按 Issue 固定。

回放前读取 [#30 原生 harness](https://github.com/ganjmeng/ComfyArt/pull/1111) 与 [#27 共用来源证据](https://github.com/ganjmeng/ComfyArt/pull/1107)。可机器校验的输入、文件哈希和角色见 [CASE.json](CASE.json)。
