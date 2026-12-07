# #1 多角度耳机实付原件与首张报价验收

锁定描述为「商品详情页，纯白无缝背景」，参考是一张耳机正面图 `ma_subject_691.png`。Lovart 项目 `2w49x952qnls` 选来源 B「只上传 1 张正面主图」和最终 1:1。尽管已有参考面板缩略图，Lovart 仍索图一次，历史用户用同一 PNG 回复。随后生成一张带编号线稿，选 1 正面全身、2 三分之四全身、3 侧面全身，只提交一次，收到三张独立原件。这是该轮选择的范围。 [历史输入与过程](https://github.com/ganjmeng/ComfyArt/issues/1002) · [700×700 参考原图](../../911/lovart-ai/20261116-multi-angle/ma_subject_691.png) · [构图选择前记录](../../911/lovart-ai/20261116-multi-angle/selection-pre-submit.png)

| 已付阶段 | Lovart 冻结 PNG |
| --- | --- |
| 9:16 九格白描线稿，1152×2048 | [耳机多角度构图线稿九宫格](../../911/lovart-ai/20261116-multi-angle/耳机多角度构图线稿九宫格.png) |
| 构图 1，正面全身，2048×2048 | [正面白底原件](../../911/lovart-ai/20261116-multi-angle/01-正面全身-耳机正面全身白底图.png) |
| 构图 2，三分之四全身，2048×2048 | [三分之四白底原件](../../911/lovart-ai/20261116-multi-angle/02-3-4全身-耳机3-4侧面全身白底图.png) |
| 构图 3，90° 侧面，2048×2048 | [侧面白底原件](../../911/lovart-ai/20261116-multi-angle/03-侧面全身-耳机侧面轮廓全身白底图.png) |

四张 PNG 的 SHA-256、尺寸和字节数与旧冻结清单一致。线稿与三张成品的可见余额分别下降 17、57 积分，共 74 积分。账目是钱包差额，归档保留其积分口径。 [旧文件清单](../../911/lovart-ai/20261116-multi-angle/files-sha256.json) · [已付成品画布](../../911/lovart-ai/20261116-multi-angle/final-output-canvas.png)

## ComfyArt 历史签收到首张报价

正式验收提交 `1fe5844c` 在中文默认流程中用同一耳机照片等比放大加白边的 201MP JPEG 夹具，选来源 B 和最终 1:1。规划器收到 1568×1176 JPEG 副本。用户送出一次、答卡一次，九格计划均描述实物结构。画面停在「线稿预览 · 1152×2048 · 9:16 · Nano Banana Pro」，预估约 14 积分，确认次数与图片任务均为零。最终画幅与中间线稿画幅各有记录。历史 QA、产品、设计签收限于这一中文首张未确认报价和放大夹具。 [报价截图](../../1003/1fe5844c/04-unconfirmed-quote.png) · [QA 签收](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-7073103752) · [产品签收](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-7073111879) · [设计签收](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-7073169687)

三次官方 DeepSeek 规划请求对应的历史余额为 ¥182.37→¥182.36，按供应商两位小数记录。应用记账为 3,298,224 nano，约 US$0.003298224，两项是独立口径。WaveSpeed 未收到图片提交，14 积分为报价。该提交历史门禁退出 0，共 5,479 项单测通过、23 项跳过、214 项浏览器测试通过，最终 squash 至 `872fecaf`。 [历史 QA 账务与门禁](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-7073103752) · [合入提交](https://github.com/ganjmeng/ComfyArt/commit/872fecaf3b610d27fe5ca2626fca907578fb2aaa)

## 后续离线回放的证据范围

后续主干 `9db92755` 的 Chromium 回放使用两次原生确认，实际走到本机模拟供应商的一张预览与三张成品。它核对每张成品使用原参考及各自裁切的单格，无新增外部费用。主干回放属于提交、裁切和交付回归。此次归档保留 Lovart 真实成片及 ComfyArt 历史签收到首张报价的范围，右侧真实生成效果仍待验收。 [主干回放和模拟请求](https://github.com/ganjmeng/ComfyArt/blob/e60bace1d98b3b44596eca9816aa862d45a9fbd3/qa/offline1002-main-browser-9db9275/REPORT.md) · [机器回执](receipt.json)
