# SONA 基准图与最终交付自检 · #1103 / #1109

四条回放均使用真实 Chromium 和 `9c52425c5fb4c684f63891f1e05e7ab12049e71b` 打包应用。前端 148 个跟踪文件逐个匹配 Git，`dist` 与 `fda8243` 相同。模型和图像 API 均在 localhost，真实供应商调用与费用为零。 [源码与产物](checkout-provenance.json) · [复现](replay/README.md) · [往轮来源门禁和 Lovart 对照](https://github.com/ganjmeng/ComfyArt/blob/3a6f27651d5d6157b0dfdbffaef397afa3a2b1e3/qa/product-website-shared-source-fda8243/REPORT.md)

| 浏览器输入 | 自检目标 / 生成 / 落图 / 缺失 | Start HTTP 202 / 模拟提交 | 实际画布 |
| --- | ---: | ---: | --- |
| 「为声屿 SONA Mini 2 设计一张官网首屏图」，模型只立基准图后声称完成 | 1 / 0 / 0 / 1 | 1 / 1 | [基准图保留和暂停提示](cases/anchor-only-explicit/05-anchor-kept-final-missing.png) · [记录](cases/anchor-only-explicit/requests.json) |
| 「设计官网首屏」，模型只立基准图后声称完成 | 1 / 0 / 0 / 1 | 1 / 1 | [基准图保留和暂停提示](cases/anchor-only-implicit/05-anchor-kept-final-missing.png) · [记录](cases/anchor-only-implicit/requests.json) |
| 固定 SONA brief，先立锚点再完成三张分区 | 3 / 3 / 3 / 0 | 2 / 4 | [1 张基准图加 3 张分区占位图](cases/anchored/05-final-canvas.png) · [记录](cases/anchored/requests.json) |
| 固定 SONA brief，Continue 恢复原始 `loose:0` | 3 / 3 / 3 / 0 | 1 / 3 | [同一任务三张分区落图](cases/uploaded-continue/requests.json) |

两个只立锚点的用例均在模型第一次声称完成后发出系统自检追问。模型仍只有文字回复，原任务以 `stuck:self_check_failed` 暂停。浏览器从实际画布图片路由取回 2048×1536 基准图，并验证原图 SHA-256 `5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2`。第一次文字收尾和终态之间的供应商统计均为 2 次询价、1 次已获批锚点提交、0 次上传。没有分区报价或新增付费提交。 [锚点报价](cases/anchor-only-explicit/03-first-quote.png) · [历史 Lovart 原图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-01.png)

正常 1+3 和续跑 0+3 均结束为 `done`。三条分区编辑各自验证同一原图摘要。四个独立 runner 都返回成功，各自的 pytest XML 均为 1 项、0 失败、0 错误。外围批处理报告了退出码 1，原因未核实。 [逐例状态](cases.tsv) · [明确一张验收](cases/anchor-only-explicit/browser.xml) · [省略张数验收](cases/anchor-only-implicit/browser.xml) · [1+3 验收](cases/anchored/browser.xml) · [Continue 验收](cases/uploaded-continue/browser.xml)
