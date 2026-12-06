# #31 专业人像验收夹具与接线说明

从冻结的人像输入和原样中文简报开始，经广场 Try、原生 composer 上传、动态问询、单张三行报价卡与一次 Start，追溯到三张实际角色交付。原图文件固定为 `person-input.png`，SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`，与当前源码和产物锁定在 `CASE-PIN.json`。源档与先前的 Chromium 测试单独保存，夹具通过路径读取。

本次可执行的 `run-offline.sh` 清空环境并使用既有 loopback C 守卫。它验证独立报价与传输守卫，并复查已归档 `cbc09225` 的真实原生 Chromium 回放。在归档回放中，实际上传这份输入、对三题零预选卡提交 A/A/A、在同一卡开启三项，三次本机 multipart 均读到原图摘要，三次请求都走 Sunburst Edit、3:4、2K。三份落板记录与对应的本机替身 PNG 哈希完全一致，自检为 3/3/3/0。没有外部请求、费用或带真实人像的右侧成品。 [摘要](verified-native-cbc09225/verified-native-receipt.json)

## 接线位置

1. 复用既有 `comfyart-1112-portrait-qa/gate-fixture/positive.py` 的 plaza/composer、原生上传、问答、画布读回和完成检查。真实运行时用真实 DeepSeek 路线替换脚本模型，并继续保存冻结原问答，不使用直接注入报价上下文的辅助模式。仅在已观察到正确一轮问询后使用实际 `ask_id` 与真实 HTTP 202。动态文案可变化，需根据题意和原选项记录角色与答复。
2. 复用 #30 的 `LocalLlmProvider._quote_steps` 和 `canvas.quote_route` 观察方式。跟踪调用作用域内的路由而不改返回值，截取有效提示词、路由 `1536×2048`、模型、占位引用 `[ref-1]` 和费用。用原生页面唯一三行报价构造 `PortraitRow`。同一实际原图形状用于所有 `generate_image` 行，必须 `content` 模式。供应商单张正式报价与三行合计一致后调用 `prepare()`。真实预算由当前用例授权传入；现有回放的价格仅为夹具单位。
3. 复用 #30 的真实供应商审计安装点，将仅匹配 WaveSpeed 原点的 `aiohttp` 请求传给 `PortraitSupplier.handle()`。守卫从真实 multipart `file` 字段读取要送出的字节并校验哈希，然后把已返回的 URL 绑定同一摘要。三个提交各引用单独已观察的 URL 或同一个安全缓存 URL，且只接受一个原图。供应商 HTTP 只保留可发布的模型、数量、摘要、任务 ID、状态及金额，未保存签名链接和密钥。独立模型请求继续复用已审核的供应商计量控制。
4. 程序通过原生 Start 后，`receipt(ask_id)` 查同一聊天的持久或正在广播的 `plan_quote.status=answered` 和 `selected=[start]`。只有此时允许上传和三个付费请求。针对每个角色在 HTTP 前进行持久的独占写入。连接断开、缺少可信任务 ID 或取消时保留原指纹并暂停后续提交。重启使用同一测试账本，已创建的文件会阻止再次授权。回执不明时只查询已知任务，禁止提交新的请求补图。
5. 处理供应商任务轮询时，将 `wavespeed._download` 的任务和 URL 交给 `allow_download()`, 再使用单独的无凭据 `ClientSession` 下载。原始文件根据任务保存。读取浏览器 `wait_generation` 和 tldraw 实际 `shape_id`、`asset_id`、`src`，用本机 `/api/view` 取回成片。显示尺寸必须 1536×2048。已锁定尺寸时原件与成片摘要相同。需要规范化时沿用生产 `cover_crop_to_lock`，比较独立复算与浏览器读回的解码像素。图像来源、技术路由和截图以实际回执为准。
6. 成片复核按下表滚动查看原比例截图和原件。每项以角色、Lovart 原图 SHA 和 ComfyArt 实际上板图 SHA 消除错位。记录的是相框内可见内容及服装、布光等审美观察。无需识别人或断言身份。使用 `review_role()` 保存每条裁图观察和布尔结果，仅三项真实右侧成品都通过才写视觉验收结论。运行时没有真实成片时输出 `pending_actual_candidate`。本次纯夹具范围内没有放行付费运行入口。

| 角色 | Lovart 冻结原件 | 实际成片要求 |
| --- | --- | --- |
| 头肩特写 | `result-03.png` | 头与肩是主体，腰和腿不可见。 |
| 半身 | `result-01.png` | 躯干与腰部可见，画面下缘在大腿上部，膝和鞋均不可见。 |
| 七分身 | `result-02.png` | 两膝均在线内，画面到小腿中部附近，鞋不可见。 |

## 本机复跑

`STUDIO_QA_OUT=/workspace/scratch/portrait-authority-local bash run-offline.sh`

输出 JUnit、持久化的三条提交记录和 `verified-native/verified-native-receipt.json`。真实媒体签署的待验项目见 `REVIEW-CONTRACT.json`。现有实际浏览器脚本/收据在冻结证据路径下，执行此命令不会修改任何产品文件或工作树。

## 已验收的浏览器命令

浏览器接线使用 `LIVE-PIN.json`，默认使用完整地复用了实际人像方案的提交 `3cecf08612bbed2d7a8e3ef7e04a49a651e4886f`。`run-browser.sh` 用外部 pytest 插件装载仓库测试宿主。工作树仅供只读，无临时 symlink 或源码改动。`run-offline.sh` 仍固定原始 `cbc09225` 历史回执。

```bash
STUDIO_QA_OUT=/workspace/scratch/portrait-native-dry-new bash run-browser.sh dry
```

真实 Chromium 低成本演练验证了 A/A/A、一个三行报价、一次 202 Start、三次真实本机 `/wavespeed/run` 和等量供应商 POST，以及三个 `/api/view` 读回图与各自真实 CDN 下载过程的替身原件一致。每次 multipart 原图摘要一致，三次交付完成，自检 3/3/3/0。三张替身媒体是几何测试图。 [原生结果](native-dry-074b5a04/browser.xml) · [本机协议回执](native-dry-074b5a04/evidence.json)

若已获得真实供应商执行授权，操作人显式运行 `run-browser.sh live --permit-real-providers`，继续通过 `STUDIO_QA_OUT` 指定一个新的私有目录。该命令初始化真实官方 DeepSeek 与 WaveSpeed，先查询余额与供应商实际价格，然后在唯一三行报价上暂停。可选 `STUDIO_QA_MAX_USD` 仅用于适用的独立授权上限。未设置时使用应用现有预算及实际供应商余额校验。脚本一直保留以当前提交缩写命名的唯一私有任务账本。

进入实时等待后对照 `02-review-ready.json`、`02-three-shot-quote.png`、冻结原图摘要及三种景别。审阅通过的操作者将 `02-review-ready.json` 的 `.release` 对象写到同目录的新 `release.json`。该对象绑定当前提交、唯一 `ask_id`、SHA、逐字节报价摘要和精确合计，写入时应使用同目录临时文件并原子重命名。实际 Start 前再次查询余额。报价过期、未收到同一对象或余额不足会取消并保存收据。遇到不合格的提示词，可在同目录用临时文件原子写入 `reject.json`，内容为 `{"release": <同一 release 对象>, "reason": "本次审阅的具体原因"}`。浏览器执行一次原生 Cancel 并验证未上传、未提交。已进入供应商提交的用例仍使用原任务收据。

此提交用生产的 Sunburst 比例模式复核尺寸。画布字节与供应商原件完全相同，误差上限为 1%，长边至少 2048。真实供应商可能交付 1664×2224，报告同时写入请求和实际尺寸。历史独立归档验证器的严格 1536×2048 条件对应原先的三张校准图。

可用 `stage_visual_review.py` 对实际已完成的 `evidence.json`、私有账本和原 Lovart 档案做逐角色对比。它检查原件与已落板 SHA 后生成三张审图照片对照和 `VISUAL-REVIEW-REQUEST.json`，实审字段保留待填写。命令拒绝替身回放作为实际视觉验收输入。

`STUDIO_QA_DRY_DECISION=reject` 对同一个 native 回放演练精确的拒绝路径。审批用例获得一次 202 Start、三个不同角色的任务和放置收据。拒绝用例获得一次 202 Cancel，供应商上传、任务、尝试凭据和钱包变化均为零。测试耗时约 10 秒。 [取消回执](native-reject-074b5a04/evidence.json) · [取消界面](native-reject-074b5a04/03-rejected.png)

## 方案、报价与实际提交一致性

在 `074b5a04` 实际三行确认后，供应商收到三个原图上传，但浏览器测试守卫在真正生成 POST 前发现实际请求多出五条生产方案参数，阻止三次生成。WaveSpeed 实扣为零且无外部任务或提交凭据。SQLite 按本机失败保守保留三条金额为零的 `unknown`，该会话未继续。 [只读核对](AUDIT-074B5A04.json)

`3cecf086` 的线下 Chromium 新回放在报价前经过实际 HTTP MCP 的 `portrait_studio_plan`，三个景别均含同一方案的五类参数。它逐条核对报价有效提示、实际提交命令及供应商围栏记录的摘要一致。一次确认，三个本机生成请求和三个落板，外部实付为零。 [方案与提交摘要](PLAN-PARITY-3CECF086.json) · [原生浏览器结果](native-plan-dry-3cecf086/browser.xml)
