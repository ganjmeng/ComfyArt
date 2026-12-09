# #1256 · SONA 带内容版本的真实 Composer 交付

实际 Chromium 在固定版本 `eeb3887955d1370b2a067c03f43f5b38f7113c69` 完成外部 ZIP 技能回放。tree `5337dc4ef6b6a72abfe73065805bd2d7d178c17a`，dist `d97f6dc535852a6912faa0757e69d7127f85ca72`。仍用同一个归档中性底稿、产品原照片及原样中文简报。[冻结输入](frozen-input.json) · [JUnit](browser.xml)

![实际 Chromium 中真实模型交付回复和同版 SONA 可编辑画板](screens/after-canvas.jpg)

修复后，终态两次针对同一画板的 `get_canvas` 结果均为 271 字符，只含目标画板与内容版本映射。首次 `export_artboard` 回执、聊天持久化工具结果、画布保存记录与冷重开的字段均为 `1ac1d64c0bd3591a16738e853794977be2181c81ccf4b2e44a9a1de783a5e5d5`，与中性底稿的版本不同。同次重开保持版本和文件配对。[版本配对](content-revision-pairing.json) · [4c944162 停点](https://github.com/ganjmeng/ComfyArt/tree/4710ca9271b7270b1fc9d7bb9e4e54542a890ef7/qa/1256-artboard-export-freshness-4c944162/sona-live-hold)

| 顺序 | 真实事件 |
| --- | --- |
| 10 | 原生导出返回带内容版本的成功回执 |
| 11 | WaveSpeed 返回最终文字 |
| 12、13 | 两次定向画板读取均返回同一个版本 |
| 14 | 应用向浏览器发出相同的最终文字 |
| 15 | 交付自检通过，导出 1、验证 1、生成 0、缺失 0 |

[工具和可见回复的事件顺序](verified-event-order.json) · [真实最终回复](verified-final-reply.json) · [终止回执](terminal-self-check.json)

1280×720 首出 PNG 和真正冷重开工具栏的 1× 下载逐字节一致，SHA-256 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`，亦与旧归档 PNG 相同。保留原照片、原版文字与图层，6,760 个像素改动都在批准区，框外、商品与右边距无差异。[同字节原生 PNG](https://github.com/ganjmeng/ComfyArt/blob/780b15912ff452773762a3ba1f510a34162302ce/qa/1226-sona-local-native-shadow-49799824/native/exact-01/after-1x.png) · [原生回执](receipt.json) · [差异回执](pixel-difference.json)

![冷重开后的原生画板工具栏 1× PNG 下载](screens/toolbar-png-1x.jpg)

同一 Composer 回放内，模型 `deepseek/deepseek-v4.1-flash-1017` 的五次纯文字请求均为 HTTP 200，实报合计 US$0.011577480。账单记录 105,742 输入 token（71,680 缓存命中）、774 输出 token、0 图片 token。外传图片、媒体报价、媒体上传与提交均为 0。截图里的余额来自本地媒体桩。[逐次响应和费用](provider-usage.json)

## 复跑

准备固定候选 checkout、Cloud Chromium / QA 依赖、neutral 原生 PNG 及其 `delivery-proof.json`、产品原图和安全环境提供的文字模型绑定。目录内保留固定外部 ZIP、动作与版本。一次真实 Composer 内最多放行 10 个文本请求，首发前保留候选专属防重记录。[Neutral 底稿](https://github.com/ganjmeng/ComfyArt/tree/1c7918546ab1beec82b5070ed3dad47f2af781ee/qa/1226-sona-photo-inset/replay/neutral) · [产品原图](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-anchor.png)

```bash
SONA_BASELINE_OVERRIDE=/path/to/neutral \
SONA_PHOTO_OVERRIDE=/path/to/supplier-anchor.png \
  bash fixture/run.sh /path/to/ComfyArt /tmp/sona-1256-new \
  /private/provider-bindings.env fixture/candidate-pins.json
```
