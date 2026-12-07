# #31 付费原件的落板后收尾回放

在 #1188 的 5eb2cd6185545cba77ed103a15293c5b8d96d3be 上复用第二次实付 WaveSpeed 原图，验证原生单行确认、原件落板、指定落板图预览与最终 Done。真实浏览器与项目走原有 Agent、报价、MCP 和画布路径。规划回复由回放脚本提供，WaveSpeed 由本地夹具回送归档原件。两家供应商均未发出外部请求，本次媒体与规划扣费均为零。 [上次实付对照](../1108-paid-single-three-quarter/REPORT.md) · [候选 PR](https://github.com/ganjmeng/ComfyArt/pull/1188)

![使用第二张实付原件完成原生收尾](verified-closeout.png)

回放确认一次 Start、一次本地提交、单个供应商原件同字节落板，产品自检为 1/1/1/0。规划器检查已核验 shape 的 view_canvas 预览后，界面显示「已落板一张七分身人像。双膝与下沿取景仍待复核。」并进入 Done。画布 PNG 与历史供应商原件 SHA-256 一致。 [回放回执](evidence.json) · [浏览器测试](browser.xml)

浏览器生成的预览经生产转换函数压成 JPEG，SHA-256 为 c469570aaaeeac4b629408c2e069b147dd2397e1aee2a3fad7497128c40715d2，与上次被拦截的精确值一致。同一请求重跑旧的只含原照白名单时，图片校验仍拒绝。修正后的夹具只在关联系统原件与画布下载同字节后，为该落板 shape 的显式预览登记一个新摘要。 [源 403](../1108-paid-single-three-quarter/reframed/blocked-provider-requests.jsonl) · [图片准入](fixture/planner_boundary.py) · [收尾回放](fixture/replay.py)

运行 fixture/replay.sh 时依次传入精确候选检出、qa/product-packaging-native-befc01b/fixture、冻结原照、历史原件及全新输出目录。执行需 Chromium、项目测试依赖、可用的本机 TCP 与共享回环限制。候选产品代码未变更。严格双膝和小腿裁切仍未通过。 [浏览器入口](fixture/replay.sh) · [历史原件](../1108-paid-single-three-quarter/reframed/three-quarter-original.png)
