# #1138 与 #1156 精确组合 Chromium 验收

候选 `218d965033bba321ce753c3409d9cbe2d51454ed`，整树 `1d8de268bb32b4a8e0964f6e1f88fbdb130a888d`，源码树 `d89e4c0a7df1e1a76a08cc3101c55f26ae57ab6d`，打包树 `b71839828cf2ca18b1b480c53ac42d7f19a06246`。真实 Chromium 使用该候选的成品页面，助手和供应商使用本机替身。6 个本机业务路径在一次 suite 内通过（36.05 秒），同一候选的显式 6 秒路径单独通过（8.29 秒）。真实外部供应商提交与花费均为零。 [四秒与回执 suite JUnit](poster-4s/browser.xml) · [六秒 JUnit](poster-6s/browser.xml)

## 桐灯双产物关联

- 两次分别使用完全相同的锁定纯文「桐灯 TONG」，在同一张零预选问卡选中轴、暖雾、瓶身反光、文字呼吸与 3:4，排除推镜、品牌蓝及指定字体。六秒对照使用冻结 Lovart E 自填原文「不要加品牌蓝；字体不要写死某一款；其余同意 6 秒无缝循环静音 MP4 + 首帧静封」。四秒右侧回归保留 `8a6de8a` 的明确四秒同意。各场在提交问询前零询价、零确认卡、零生成。 [四秒问询](poster-4s/04-motion-selected.png) · [与左一致的六秒问询场景](poster-6s/04-motion-selected.png)
- 各场只有一张覆盖静帧和循环的确认卡（模拟 12+18=30 积分）和一次真实 Start HTTP 202。其后才各有两次本机生成 POST。`quote_plan` 用 `source_step=1` 表示尚未存在的依赖，等 1536×2048 PNG 实际落画布后才提交短循环。实际动画入参中的 `_approved_source` 与 `wait_generation` 的 `placed_output` 三元身份完全相同。供应商替身的 `image` 和 `last_image` 指向同一个上传源，文件 SHA-256 `fc4b5e84a9d378c9c8e8c12285a3bbe11a4b67107c13cb4c3a1a831a896da67a`。 [四秒确认卡](poster-4s/full-one-quote.png) · [四秒原始请求](poster-4s/full-wire.json) · [六秒原始请求](poster-6s/full-wire.json)
- 各场两种媒体均实际落在浏览器画布。画布真实悬停触发 `<video>` 解码，测到对应 4 秒或 6 秒、48×64（3:4）、`muted=true`、`loop=true`。主产物计数及用户明示额度保持 1。收尾一直没有第二张确认卡，默认可见文本无厂商路径或模型名。截图里左右纯色是模拟静帧和模拟视频，尺寸缩减用于本机验证。 [四秒画布](poster-4s/full-canvas.png) · [六秒画布](poster-6s/full-canvas.png)

## 确定性拒绝

在同一问询加入明确动效参考，替身目录预检显示一条具体能力原因。该轮价格探测、报价卡、重试控件、浏览器生成请求、供应商模拟 POST 均为零。结构化 stop 为 `error:quote_route_refused`，持久化运行停止。旧运行 Continue 返回 409，发送删去附加参考的调整请求可以创建并完成新的 turn。 [拒绝截图](reference/reference-refusal.png) · [409、零报价和新 turn 原始证据](reference/reference-wire.json)

## #1156 服务端保护的图片回执

托管检查用受控 Start 重放批准，在真实浏览器中处理 MCP 命令及 HTTP。价格重验、Stop、holder / task 校验和使用账本为实际产品路径。表中美元是替身用量值。

| 场景 | 实际观察 |
| --- | --- |
| 模拟价格持平 | 浏览器 HTTP 200，使用已登记的 command/holder，服务端 `ws:task1` 与浏览器回执、最终 MCP holder 一一匹配。模拟供应商 POST 1 次，图实际落画布，用量 `done / US$0.04`。 [画布](managed/managed-same-price.png) · [原始回执](managed/managed-same-price.json) |
| 模拟价格 US$0.04→US$0.27 | 浏览器提交 HTTP 409 `approved_price_changed`；真实浏览器回执与 MCP 均为明确未提交、未扣费，账本 `failed / 0`，模拟生成 POST 0。 [原始回执](managed/managed-price-increased.json) |
| 服务器重新询价期间 Stop | 暂停本机免费价格响应，实际 `/bot/chats/.../stop` HTTP 200 后填充响应。接续生成 handler 返回 409 `approved_image_cancelled`，浏览器正常发送取消回执，MCP 明确无提交/扣费。账本 `failed / 0`，模拟生成 POST 0。 [Stop 时序与真实回执](managed/managed-stop-during-reprice.json) |
| 供应商接纳后丢失浏览器回执 | 浏览器生成 HTTP 200，替身已接纳一次且返回 `ws:task1`。截留浏览器真实成功回执后，服务保持 `possibly_billed=true`，用量 `unknown` 和金额空。同一图像工具再次调用未发出第二个供应商 POST，未再次询价/审批，迟到的原回执因命令到期被拒绝。 [原始接受、回放及账本证据](managed/managed-missing-browser-receipt.json) |

冻结 Lovart 左侧实际完成 1536×2048 静帧，暖金雾、居中玻璃香氛瓶、上「桐灯」下「一室暖光」。静帧自动扣 15 Lovart credits，126 的未确认视频报价之后无真实 MP4 和无额外扣费。当前验证证明应用时序与本机媒体交付，真实成片画风、视频印字与无缝性仍待供应商验收。 [真实左侧截图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [真实左侧 PNG](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/Rs3FIhZJfiBn7gJO.png) · [固定归档](https://github.com/ganjmeng/ComfyArt/tree/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster)

[`launch-browser.sh`](launch-browser.sh) 从指定 checkout 验证三棵 Git 钉，再串行启动 Chromium。[`REPLAY-CONTRACT.md`](REPLAY-CONTRACT.md) 说明参数及本机范围。初次捕获把聊天视频缩略与鼠标悬停才解码的画布视频混用了，部分回执也早于 HTTP 观察完成。最终用例显式等待实际画布 `video` 和浏览器回执。早期诊断保留在 scratch，正式包使用精确候选最终两条全绿运行。 [结构化摘要](SUMMARY.json) · [脱敏检查](SANITIZATION.txt) · [文件校验](SHA256SUMS)

## 组合定向测试和独立复审

同一提交的后端定向 328 项通过，含错误页面、项目、动作和普通 ACP 模型显示的 15 项。TypeScript 通过，两次干净 Vite 构建的 148 个 dist 文件与 Git 逐字节一致。独立探针复现旧版迟到回执误计入新轮次，候选将结果留在原轮次。另验证 $0 批准只认领一次、项目更换阻止交接、错误 holder 保留原等待，以及正确的关联动画动作被接受。 [构建与 328 项](INTEGRATION.md) · [跨轮次探针](late-private-image.txt) · [命令来源探针](protected-command-origins.txt)

完整门禁分开跑。第一份检出这个精简组合的精确提交。第二份检出 `f49eb071802525cae718bf2beb5c39a518a5282f`，保留同一产品源码和 dist，仅增加 #1162 和 #1164 的 16 条测试/夹具路径。两份原作业运行仓库标准门禁，门禁进程只允许回环。 [精简提交](https://github.com/ganjmeng/ComfyArt/actions/runs/47599914990/job/145925510775) · [加入完整离线测试基线](https://github.com/ganjmeng/ComfyArt/actions/runs/47600352665/job/145926890178)

精简组合发现主干继承失败和一条仍假设技能未注册的旧比例测试。修订只迁移原 #1174 的兼容夹具，保留产品源码和构建。两条完整门禁的实际对照、修订候选的 7 项同提交 Chromium 与第三次托管门禁见共享报告。 [门禁对照](../hosted1138-approval-gates/REPORT.md)
