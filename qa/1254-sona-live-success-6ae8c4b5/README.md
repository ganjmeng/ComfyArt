# #1254 · SONA 原生导出的真实语言模型正控

精确验证 `6ae8c4b54d546113f2218e8718a37f1db62b9ce9`，tree `fd4fa4fe2821ab819bc3bd7a6f7f50051c3374ba`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。一次实际 Chromium Composer 回放通过。用的是既有 SONA 外部 ZIP、原样的中文输入和同一个已归档实际画板。[冻结输入](frozen-input.json) · [JUnit](browser.xml)

![实际 Chromium 中的真实模型最终回复与 SONA 画板](screens/after-canvas.jpg)

WaveSpeed DeepSeek 返回最终文字时，原生 1× 导出已完成。应用再读两次实际画板，通过最终自检后才将这段相同文字发到浏览器并结束。真实模型最终文字、可见增量与持久化最终块一致。终止状态为 `done`，自检 `pass`，导出 1、验证画板 1、生成 0、缺失 0。[完整事件顺序](verified-event-order.json) · [最终回复](verified-final-reply.json) · [终止回执](terminal-self-check.json)

| 顺序 | 实际发生 |
| --- | --- |
| 10 | 共享 `export_artboard` 成功 |
| 11 | WaveSpeed 返回真实模型最终文字 |
| 12、13 | 两次真实 `get_canvas` 完成 |
| 14 | 应用发出最终可见文字 |
| 15 | 应用报告 `done` 和通过的交付自检 |

真实 WaveSpeed `deepseek/deepseek-v4.1-flash-1017` 文字请求 5 次均为 HTTP 200，供应商报数合计 US$0.008120628，105,275 输入 token（其中 82,688 缓存命中），707 输出 token。图片 token、外传图、媒体报价、上传和提交均为零。截图右上角余额来自本地媒体桩。[逐次费用与 usage](provider-usage.json)

1280×720 原生 PNG 和冷重开后原生工具栏 1× 下载同 SHA-256 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`，与上次归档的真实原生导出完全同字节。保留原照片与 17 个文字层，只有批准框内 6,760 像素改变，商品、右边距及框外均无差异。[冷下载截图](screens/toolbar-png-1x.jpg) · [原生回执](receipt.json) · [像素回执](pixel-difference.json) · [同字节原生 PNG](https://github.com/ganjmeng/ComfyArt/blob/780b15912ff452773762a3ba1f510a34162302ce/qa/1226-sona-local-native-shadow-49799824/native/exact-01/after-1x.png) · [前一次真实模型回放](https://github.com/ganjmeng/ComfyArt/tree/f0a6422ae8b079bbee600365f4e68a0b9c8f41cf/qa/1250-sona-shadow-external-recovered-ab6da06a)

## 复跑

使用带 `dist` 的干净精确检出、Cloud QA 依赖与 Chromium。准备 neutral 的 `model-export.png` 和 `delivery-proof.json`，已归档的产品原图，以及由安全环境提供的 WaveSpeed 文字模型绑定文件。固定照片与输入 PNG 的 SHA 已保存。此测试实际产生语言费用。一个隔离 fixture 目录至多开启一次真实 Composer 尝试，首请求前生成并保留计费防重标记。[Neutral 底稿目录](https://github.com/ganjmeng/ComfyArt/tree/1c7918546ab1beec82b5070ed3dad47f2af781ee/qa/1226-sona-photo-inset/replay/neutral) · [产品原图](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-anchor.png)

```bash
SONA_BASELINE_OVERRIDE=/path/to/neutral \
SONA_PHOTO_OVERRIDE=/path/to/supplier-anchor.png \
  bash fixture/run.sh /path/to/ComfyArt /tmp/sona-1254-new /private/provider-bindings.env
```
