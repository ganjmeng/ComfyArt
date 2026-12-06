# 同一张 PNG 恢复入画布 · #1103

用同一份 SONA brief 和未经重编码的 Lovart 原图，在 Chromium 验证 #1109 同步候选上叠加通用 PNG 修复。精确候选 `b748e4d3e424ac75a530f01e14544a7621f516d4`，父节点 `94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b`，通用修复原提交 `5a30b9d27e6c0fb6801c488cac18cea9fee2bec5`。Browser bundle 与父节点逐字节相同。 [源码及产物摘要](source.json)

| 原图复现 | PNG 修复后 |
| --- | --- |
| 向本机模拟供应商回传合法 PNG 后，通用检测误判为 SVG。图像等待返回错误，锚点未落画布。 [94dcc27 的失败请求](https://github.com/ganjmeng/ComfyArt/blob/b2fdad66daaf15b98129efbffe0c8768cb3d66b5/qa/product-website-94dcc27/cases/archived-png/requests.json) · [错误现场](https://raw.githubusercontent.com/ganjmeng/ComfyArt/b2fdad66daaf15b98129efbffe0c8768cb3d66b5/qa/product-website-94dcc27/cases/archived-png/diagnostic.png) | 原始 PNG 落画布后，三条分区编辑请求复用同一原文件。两个 Start 均返回 HTTP 202，最终画布包含一张 2048×1536 锚点和三张 2048×1152 分区占位图。 [修复后画布](04-final-canvas.png) · [请求记录](requests.json) |

原图 3,923,424 字节，SHA-256 `5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2`。本机返回原图与三个分区复用的唯一供应商媒体上传均为这个摘要，维持 PNG 原字节。两次模型报价、四次模拟提交和一个媒体上传均在本机。真实供应商调用和费用为零。分区截图使用替身占位图，真实视觉验收仍单独进行。 [Lovart 固定原图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-01.png) · [锚点报价](02-first-quote.png) · [分区报价](03-section-quote.png) · [测试结果](case.log)

复现沿用 94 的回放脚本。将 `replay.py` 的 `HEAD`、`TREE` 指定为随附参数，保持 `anchored` 模式，并将原始归档 PNG 作为 `SONA_REFERENCE_PNG`。保留原始元数据，跳过 `prepare_reference.py`。 [基线回放依赖](https://github.com/ganjmeng/ComfyArt/tree/b2fdad66daaf15b98129efbffe0c8768cb3d66b5/qa/product-website-94dcc27/replay) · [参数与原始摘要](replay-options.json)
