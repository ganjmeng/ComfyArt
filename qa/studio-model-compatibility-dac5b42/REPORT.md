# Studio Model 单图比例兼容复验 · #1101 / #1107

在精确候选 `dac5b42e75ad18ac11f09e6f9adafd39ad6f7ab1` 上用 Chromium 复验两条单图流程。148 个前端跟踪文件逐个匹配 Git blob，产物与 `058ea75` 相同。模型和图像 API 使用本机替身，真实费用为零。 [源码与产物](checkout-provenance.json) · [逐例结果](cases.tsv) · [沿用的固定回放脚本](https://github.com/ganjmeng/ComfyArt/tree/b98c686ee4cc4cf8c207576d037919234cc2959b/qa/studio-model-source-ratio-058ea75/replay)

| 浏览器输入 | 模型提议 | 两次询价及一次 Sunburst edit | 画布 |
| --- | --- | --- | --- |
| 中文 brief 未指定比例 | 16:9 | 3:4、2K | 1536×2048，8.00 秒。 [截图](cases/default-portrait/04-canvas.png) · [请求](cases/default-portrait/requests.json) |
| 英文 brief 以 `Use a full-frame aspect ratio of 16:9.` 结尾 | 3:4 | 16:9、2K | 2048×1152，7.47 秒。 [截图](cases/requested-wide/04-canvas.png) · [请求](cases/requested-wide/requests.json) |

两条回放都完成两张零预选问询卡，浏览器两次回传来源仍有效，服务器均响应 HTTP 200。每条只确认一次报价、提交一次编辑，原服装上传的 SHA-256 都为 `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165`。画布的棚拍图为尺寸匹配的替身。 [历史 Lovart 对照](https://github.com/ganjmeng/ComfyArt/blob/1c62439f478f2fc08b811b32ee8585a12b5dd3cf/qa/studio-model-31975d0/REPORT.md)
