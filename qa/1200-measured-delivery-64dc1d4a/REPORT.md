# #1200 最终提交浏览器验收

精确提交 `64dc1d4ad8f340e28003e06ba04e0939908a8071`，tree `b89128c3eb7aec216d8013555c960f0dc1d2ed05`，dist `4268f209ddceedee519f6e6b474af5cb3c0cfaa3`。普通 Agent 原生流程三项 Chromium 回放通过。规划和供应商使用归档回环夹具，无外部请求、新成图或新增费用。 [原始归档和拒绝回放脚本](https://github.com/ganjmeng/ComfyArt/tree/7f779a84aaddf7d414a13f0a76239c9df971e040/qa/1198-approved-reference-edit/fixture)

| 场景 | 原生结果 | 上传 / 回环生成 |
| --- | --- | --- |
| 请求 Sunburst Edit 3:4、4K、3072×4096 | Start 202，等待回执、聊天完成行、画布原件均为 2480×3312。单独的后续请求句保留 3072×4096。 | 1 / 1 |
| 报价后禁用 Sunburst | Start 202，`approved_model_changed`，应用生成入口调用 0。 | 0 / 0 |
| 本地精确报价 US$0.1755 抬升为 US$0.20 | Start 202，应用生成入口 409，`approved_price_changed`。 | 0 / 0 |

两条拒绝保留目标交付自检，记录已交付 0、缺 1，且显示「这次图片编辑未提交，也未扣费。请重新报价并确认开始。」 [正常交付](dimensions/receipt.json) · [禁用模型](unavailable/receipt.json) · [价格变更](price-rise/receipt.json)

请求的 3:4 是画面档位。实际 2480×3312 的 PNG 宽高比为 155:207（约 0.74879）。下载和浏览器解码与历史原件一致，SHA-256 为 `5b4591a6d9eb72e5a1fec5532f8c003ac3ccdf7f7a524a48e4b488c4b31dac38`。 [请求确认](dimensions/01-requested-3072x4096.png) · [交付画布](dimensions/03-canvas-actual-pixels.png)

`fixture/run.sh` 可用 `fixture/64dc1d4a-pin.json` 复跑尺寸。其余两例直接使用已归档的 #1198 `fixture/run.sh`，设置同一 `REPLAY_PIN`，分别指定 `REPLAY_MODE=unavailable` 和 `REPLAY_MODE=price-rise`。 [复跑环境](fixture/README.md)

在同一集成源通过 298 项定向回归。#1200 的 `b65ece6e` 明确阻止已知零提交的图片步骤进入已完成进度，禁用和涨价两个用例在旧版复现。独立 PR 定向 138 项通过，旧版同样失败的 LoopGuard 项在该轮单独记录。 [总回执](receipt.json) · [PR 标准 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47765848188) · [集成原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47765913467)
