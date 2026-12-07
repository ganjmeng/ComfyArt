# #43 PULSE-84 CRT 真实出图

精确候选 `e2bfeb6c`，使用冻结的中文简报及 Lovart 的三项答复，经典绿磷光、示波器／振荡器与 16 步音序器、4:3，只交付一张。没有参考图上传。真实 DeepSeek Flash 先问询，应用 Auto 选择 `GPT Image 2.6 Flare`。WaveSpeed 新鲜官方报价 US$0.09，通过一次原生 Start 202，真实生成请求一次，供应商实扣 US$0.09。三次尝试的 DeepSeek usage 合计估算 US$0.007399464。前两次分别停于长问卡翻转与旧夹具的模型预设，均未提交 WaveSpeed 生成。 [原生费用回执](approval-ready.json) · [三轮记录](preflight/) · [任务和账务](live-evidence.json)

| Lovart 冻结真图 | ComfyArt 本次实付真图 |
| --- | --- |
| ![Lovart 的 CRT 主视觉](https://raw.githubusercontent.com/ganjmeng/ComfyArt/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png) | ![ComfyArt 的实付 CRT 主视觉](comfyart-provider-original.png) |

![同宽 512px 的构图、标题与模块对照](visual/compare-512.png)

- ComfyArt 的品牌标题、波形、振荡器参数和音序器层级清楚。黑底绿磷光、硬像素和扫描线贯穿全图，文字和主标签可读。Lovart 的实物合成器、法文叠窗、人物与多种波形提供更强的物件叙事。
- ComfyArt 音序器印出了连续的 1–16，实际绘制四轨和亮块。播放头压住 9／10 之间的格线，13／14 附近出现额外细格。一位审阅数到 17 区间，另一位能按编号定位 16 步但同样指出格线瑕疵。Lovart 原图也印 1–16，网格目测为 11 个可见位。严格 16 步对齐待修。 [ComfyArt 局部](visual/comfyart-sequencer.png) · [Lovart 局部](visual/lovart-sequencer.png)
- 目标 2048×1536，原始 PNG 与浏览器画布下载实测均为 2224×1664，SHA-256 完全一致。画布 Done，目标、生成、落板、缺失分别为 1、1、1、0。严格尺寸断言失败，保留失败记录。本案暂未记效果通过。 [真图落板](canvas.png) · [尺寸断言](browser.xml) · [总回执](receipt.json)

画布截图对应当前产品候选。既有同产物集成门禁 E2E 216 项通过。正式视觉与发布签收待规格修复后进行。 [候选 PR](https://github.com/ganjmeng/ComfyArt/pull/1136) · [同产物门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47703083417)

同一实付原件已通过可移植的零费用原生回放，仍复现尺寸未达标。一次 Start、一次回环请求、同 SHA 交付和 Done。 默认双路回归 6 项通过，真实原件单路通过，无外部请求。 [运行说明](fixture/README.md) · [回放回执](replay/paid-original-replay-evidence.json) · [测试日志](replay/portable.log)
