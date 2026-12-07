# #911 第 35 项白墙同源姿势裂变

2026-12-07 在 [#1117](https://github.com/ganjmeng/ComfyArt/pull/1117) 的草稿头 `8cde3ad3bc8aa12be8ceb4c7b8cf2fe487d54353` 执行。编译产物树 `884ffb492d25867ae03596f87d8277328f8f7e60`。原照 1776×2368，SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`。Lovart 和 ComfyArt 使用同一原照和简报。Lovart 的四张原件均为 3584×4800，共 159 积分。 [冻结的 Lovart 原件、问答与费用](../../911/lovart-ai/pose-fission/notes.txt) · [原件回执](../1117-pose-originals/receipt.json)

![同源四张逐槽对照。上为 Lovart，下为 ComfyArt，原件等比例缩略](comparison.jpg)

## 交互、落板与账务

广场入口先零费用索取原照。把同一张图片通过聊天附件上传后，镜头卡无预选。选择 A 后显示四行报价，再明确确认一次。正式报价每张 US$0.126，合计 US$0.504。一次源图上传、四个实际 WaveSpeed Nano Banana Pro Edit 2K 任务、每个任务一个引用和一张 1792×2400 PNG。四张画布下载与供应商原件的 SHA-256 逐张一致。Usage 四条共 US$0.504，等于余额差额。画幅请求 3:4，交付文件宽高比相对偏差约 0.44%。 [原照等待截图](paid/00-source-request.png) · [镜头方案截图](paid/01-shot-plan.png) · [四行正式报价截图](paid/02-four-line-quote.png) · [画布落板截图](paid/03-canvas.png) · [浏览器和账务回执](paid/receipt.json)

规划器使用冻结的本地响应，成片均为供应商实付原件。应用终态为 `done`，内置自检为 `skip`。画布截图去掉含余额的顶部 36 像素。费用依据用户当前允许真实测试的授权执行，US$0.504 高于早期票中 US$0.45 的验收估值。

## 两人独立审图

| 槽位 | ComfyArt 对照结果 |
| --- | --- |
| 01 正面全身 | 双手插袋，双鞋完整。人物比例、服装、白墙和软光连贯。 [原件](paid/shot-1-original.png) |
| 02 七分倚靠 | 双手交叠、看向画外，鞋和脚踝出框。裁切明显比 Lovart 紧；审图对是否恰落在小腿中段有分歧。比获批方向更偏正面，留白主要在画面右侧。 [原件](paid/shot-2-original.png) |
| 03 膝上行走 | 步态和自然垂臂可辨。仍拍到小腿和鞋，未达获批膝上裁切。Lovart 第 03 张同样露鞋。 [原件](paid/shot-3-original.png) |
| 04 侧身回望 | 侧身、回眸和抬手可辨，双鞋与全身在画内。 [原件](paid/shot-4-original.png) |

人物、黑背心叠白长袖、卡其裤、肩包、白墙凹槽柱与柔光整体统一。四槽同源实付、落板、账单已核对。整套效果部分达标，03 严格裁切仍需修复，02 留白和侧身角度仍有偏差。正式产品、设计、QA 签收和合并候选发布门禁待办。

## 回测夹具

[夹具](fixture/) 保留简报、原照校验、四个镜头、实际报价／确认、每槽一次提交限制及画布字节断言。初次零费用验证发现排除列表里的 `typography` 误触发密集排版路由。正式试跑用意义相同的独立否定句恢复预设摄影模型，原始与本轮措辞均保留在 [CASE.json](fixture/CASE.json)。组合等待分两次取各两张，避免长工具结果超过当前上下文截断线。共四个付费任务，无补单。

可在固定提交的完整工作树运行以下命令。提供该版本的 Python 测试依赖及 Chromium。在只有回测需求时使用 `replay`，它拒绝外网并让四份实付 PNG 同一组哈希重新走真实浏览器落板，产生零新增供应商账单。

```bash
export POSE_QA_CHECKOUT=/path/to/ComfyArt
export POSE_QA_EVIDENCE_ROOT=/path/to/review-assets
e="$POSE_QA_EVIDENCE_ROOT/qa/1117-pose-fission-paid-8cde3ad3"
export POSE_QA_REPLAY="$e/paid"
bash "$e/fixture/run.sh" replay /tmp/pose-fission-replay
```

[零费用回放回执](replay/receipt.json) · [初次正式报价预检](preflight/quote-02-receipt.json) · [原件校验和](originals.sha256)
