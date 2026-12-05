# #1174 动态海报整包 Chromium 复验

确切候选 `b6f655bbef1293eaa87778a9ea948daf983251b9`，源码树 `1e7d9d3d4d6b6054a2e710d65df181529914b84e`，`dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。相对 `fab9641` 只调整两份静态测试，20 项相关测试通过。 [测试输出](frontend-contracts.log) · [上一提交原版完整门禁](https://github.com/ganjmeng/ComfyArt/blob/b1d9487ce952a88ec8cb8d3dedbf584543ebde8d/qa/offline1174-hosted-gate-fab9641/REPORT.md) · [当前托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47580912405/job/145864908504)

真实 Chromium 与本机模拟供应商完成「桐灯 TONG」回放。问询无预选，回答前没有报价或提交。只有一张 30 积分的模拟报价卡。按一次继续生成后，实际应用依序发送 1536×2048 静帧与 4 秒 3:4 无音轨短循环。静帧真正放入画布后，其上传作为循环首尾帧。报价卡和完成步骤不显示模型名称。 [问询](full-questions.png) · [整包报价](full-one-quote.png) · [完成后的画布](full-canvas.png) · [请求与回执](full-wire.json) · [Chromium 日志](browser.log)

Lovart 冻结记录保留真实 1536×2048 静帧和 15 积分扣费，后续 126 积分动画报价尚未确认。当前右侧验证用 1536×2048 合成静帧和 48×64 的 4 秒合成视频，真实供应商费用为零。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/4d91c0f200bd4b2e50d057f57942ac849da4706f/911/lovart-ai/animated-poster/03-turn1-top.png) · [Lovart 画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [Lovart 原图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png) · [合成视频检查](ffprobe.json)
