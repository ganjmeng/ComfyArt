# #1256 · 带内容版本的 SONA 真实文本回放停点

实测 `4c944162808d5c4616efaa30483625fc325f29fd`，tree `55c84dea434daa39919763df0a62b160c4a88be3`，dist `4d4616b8e519c0f72333265e9bae6d7eb0cfb730`。使用原外部 ZIP、同一实际画板及相同中文编辑简报。此次真实 Composer 在最终回复前停止。原生导出和版本匹配已观察到，终态交付和冷重开保持待验。[冻结输入](frozen-input.json) · [Chromium 回执](browser.xml) · [离线自检 95/95](offline-self-check.xml)

![此次真实回放开始时的中性灰实际画板](screens/before-canvas.jpg)

1. 实际 `export_artboard` 成功，保存 1280×720 PNG。首次工具回执及其持久化聊天结果均含同一个内容版本 `158c96a0e43fbe57d0de533de60244dca3b0878f2393c6c90f18d8be13742915`。
2. 模型随后主动请求 `get_canvas` 的 `export_revisions_for`。浏览器原生完整响应确认同一版本。回到规划器的工具结果经通用头部截断，4,076 字符的结果保留了部分形状和截断提示，版本映射被截掉。
3. 模型在其间尝试一次安全的 `update_plan`，被本次沿用的夹具白名单拒绝。第七次真实文字请求后，夹具在发送前阻止第八次。终态是错误及未完成自检，未收到模型最终回复，也未执行冷重开核对。[完整事件序](verified-event-order.json) · [版本、截断和夹具拒绝](observed-version-and-clipping.json) · [终止回执](terminal-self-check.json)

七次 WaveSpeed DeepSeek 文字请求全部 HTTP 200，响应报费合计 US$0.013752048。外传图片、媒体报价、上传与提交均为零。截图余额为本地媒体桩。[逐次账务](provider-usage.json)

首次工具回执里的 PNG SHA-256 为 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`，与已有可读取的原生 PNG 摘要一致。该归档 PNG 是前一次交付证据，本轮缺少冷重开下载。[此前原生 PNG](https://github.com/ganjmeng/ComfyArt/blob/780b15912ff452773762a3ba1f510a34162302ce/qa/1226-sona-local-native-shadow-49799824/native/exact-01/after-1x.png)

`fixture/` 记录当前失败输入和防重策略。本轮实际开过一次，保持原尝试记录，未在该 SHA 重投。后续候选需重新验证定向响应完整性及用户可见最终回复。
