# 北岸一号两张 WaveSpeed 实付原件

候选 9cf4b30f 使用冻结简报和同一答项，在 ComfyArt 原生 Composer 完成两次独立 Start。源图官方报价 US$0.09，海报官方报价 US$0.1035。两次报价分别收到一个供应商任务，Usage 和钱包差额均为 US$0.1935。生成阶段规划遵循冻结夹具。官方 DeepSeek 三组问卡已经另行实测。 [实付回执](receipt.json) · [官方问卡回执](../photo-split-poster-c7c115b3-planner/REPORT.md)

| Lovart 实付源图 | ComfyArt 实付源图 |
| --- | --- |
| ![Lovart 9:16 江岸源图](../../911/lovart-ai/photo-split-poster/originals/mEIVzUYDWb9mNgem.png) | ![ComfyArt 实付江岸源图](originals/source.png) |

| Lovart 实付海报 | ComfyArt 实付海报 |
| --- | --- |
| ![Lovart 3:4 海报](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png) | ![ComfyArt 实付海报](originals/poster.png) |

源图解码 1440×2560，成品解码 1664×2224，距精确 3:4 约 0.24%。画布下载与两张供应商原件分别同 SHA，海报提交的唯一上传与已落板源图同 SHA。两张资产均在原生画布解码可见。 [原生画布](comfyart-canvas.png) · [任务和上传事件](wavespeed-events.jsonl)

两位独立审阅通过该静态简报的视觉检查。海报在 x=832 左右等分。左半经过重新取景，仍可辨认源图的斜拉桥、尖顶楼、夕阳反光、客船和石栏。右半的圆形、色块与曲带呼应夕阳和江水，只保留「北岸一号」。Lovart 更克制，纸纹、几何楼群和栏杆对实景的呼应更具体，历史图另印了未确认的副标题。两侧江岸均为生成示意。 [冻结答项](fixture/CASE.json)

当前实付工作流以 Done 结束。终态回执错误地记录预期 1，实际生成并落板 2。准确的原始回执保留在此。产品设计正式签收与发布验收仍待。 [原始终态字段](receipt.json)

## 共享终态核对回放

复用 #1182 的分段批准回执与同前端产物的发布前置。在 6ef34f3d，用现有报价键结构接入共享核对。在三条 Chromium 场景中使用同一批实付媒体作为本地返回。完成分支正确记 2/2，同 SHA 保留两张图。已批准海报失败时记 1/2，并点名缺少「北岸一号」。取消第二次报价仅有一笔源图提交，零海报上传，保留取消语义。三个回放均通过，新费用为零。278 项定向测试通过。 [完整交付](replays/start/start-receipt.json) · [海报缺失](replays/missing/missing-receipt.json) · [取消海报](replays/cancel/cancel-receipt.json) · [定向测试](gate/delivery-unit.xml)

整合原版门禁退出 1。日志保留实际失败项。正式 #1193 的实付证据仍对应 9cf4b30f。整合分支验证共享计数与相同前端产物，正式发布及签收待验。 [整合候选](https://github.com/ganjmeng/ComfyArt/commit/6ef34f3d5a28cf0d719a0f46a79f9ba05121a966) · [原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47781843946)

[门禁原始摘要](gate/original-gate.log) · [可运行的回放入口](replay-fixture/README.md)

原版门禁实跑 215/215 项 E2E，单测仅退款重试夹具失败。夹具的成功等待结果漏传形状 ID，与原生 wait_generation 回执不一致。已在 f8c838f9 补齐形状 ID，保留原退款、重试、计次和防重复扣费断言。原问题单测重现后，52 项相关离线测试通过。生产源码和前端产物与 6ef34f3d 相同。 [失败重现](gate/fixture-contract-red.xml) · [修正后回归](gate/fixture-contract-green.xml) · [原版全量重跑](https://github.com/ganjmeng/ComfyArt/actions/runs/47784496748)

修正后的原版门禁退出 0，单测 6,522 通过、26 跳过，串行补项 44，E2E 215/215，Node 462。 [修正后原版门禁摘要](gate/rerun-original-gate.log)
