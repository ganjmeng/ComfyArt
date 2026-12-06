# #1103 / #1109 · 声屿 SONA 产品官网

同步候选 `94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b` 保留 Draft #1109 `587195447e1dd2d4eba94c5fa83c64df19dffdc3` 和主干 `9db927553255a86a232e4efd698da977db7cac9e` 两个父节点。Product Website 的默认分区为 16:9，Premium Website 保留主干的 1:1 默认契约。`api` 与主干逐字节相同。TypeScript 通过，两次 Vite 构建的 148 个追踪文件逐字节一致。885 项定向回归和 16 项 Chromium 注册表及媒体验证通过。 [源码及产物摘要](source.json) · [验证记录](verification.log)

## 同 brief 画布对照

| Lovart 历史真实结果 | ComfyArt 本机 Chromium 回放 |
| --- | --- |
| [产品锚点](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-01.png) · [首屏](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-02.png) · [核心卖点](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-03.png) · [规格对比](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-04.png) | [先立锚点的最终画布](cases/anchored/04-final-canvas.png) · [已有上传的最终画布](cases/uploaded/04-final-canvas.png) |
| 历史 66 积分，一张 2048×1536 锚点，三张 2048×1152 原图 | 替身报价 9 + 32 积分；一张 2048×1536 锚点，三张 2048×1152 占位分区。真实费用为零。 |

固定输入和 B / C / A 答项可以直接核对。三个问题均未预选。Playwright 操作已打包的 Chromium 应用，模型与图像供应商均由 localhost fixture 提供。锚点路径在第二次 Start 之前已从画布获得真实 shape，三个分区均使用相同的参考图上传摘要。已有上传路径只显示一张三行报价，三张分区复用已上传图片。每次 Start 均返回 HTTP 202。真实分区视觉、文案可读性和真实费用仍待验。 [输入及答项](frozen-brief.json) · [问询截图](cases/early-missing-ref/01-intake.png) · [锚点报价](cases/anchored/02-first-quote.png) · [分区报价](cases/anchored/03-section-quote.png) · [锚点请求](cases/anchored/requests.json) · [上传请求](cases/uploaded/requests.json)

## 独立复现的两项缺口

- 缺源提前报价。模型替身跳过锚点，以零参考提出三个分区。应用显示三行报价，Start 后三次本机文生图请求都没有参考，上传数为零。这份替身对照仍需通用来源约束。 [缺源报价](cases/early-missing-ref/02-first-quote.png) · [缺源画布](cases/early-missing-ref/04-final-canvas.png) · [提交顺序和请求](cases/early-missing-ref/requests.json)
- 原始锚点 PNG 在供应商替身结果下载后被通用 SVG 嗅探误判，等待返回错误且未落画布。原图的 PNG `caBX` 辅助块携带 C2PA 数据。正向对照使用相同 RGB 像素的无损 PNG，原始文件仍固定在 Lovart 归档中。 [原始 PNG 回执](cases/archived-png/requests.json) · [错误画布](cases/archived-png/diagnostic.png) · [原图文件与像素验证](lovart-originals.json) · [两份 PNG 的像素摘要](raster-provenance.json)

请求记录保留模型、比例、真实 HTTP 状态、提交顺序、参考图摘要和原图尺寸。浏览器标识改为每条路径内稳定的别名，去除临时审批标识、会话字段及无关模型日志。四个运行均无非回环请求。 [复现环境及依赖](replay/README.md)
