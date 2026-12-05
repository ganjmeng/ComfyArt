# #1156 最终目录检验与 Chromium 编辑复验

固定提交 `f9b60aab7e00be38d585f918db6dc7336fcbc939`。第一次修正将冷目录中显示的报价模型写入批准行，在浏览器和 WaveSpeed 外发前校验。独立复审补充一个反例：最终目录已移除已批准的 Qwen ID，静态配置仍保留它。上一提交返回 HTTP 200 并向模拟供应商 POST 了空 payload。最终提交返回 HTTP 409、`charged_usd=0`，没有上传、报价或提交。

检查基于外发处获得的 WaveSpeed 目录快照，沿用共享目录缓存。模型仍存在时，只能发送批准的同一模型。独立复审覆盖旧批准仍可回放原回执、同模型不同批准行各自结算、目录错误不触发提交。

413 项定向通过。使用仓库样例中登记的 Flare Edit 元数据，实际本机 MCP、Start、Chromium、WaveSpeed 和 SQLite 各环节读到相同的 `openai/gpt-image-2.6-flare/edit`。上传一个合成参考，模拟供应商提交一次，画布保留参考并放置图像。实际供应商调用和费用为零。

![最终提交中使用合成参考验证的图像编辑画布](synthetic-edit-canvas.png)

[413 项定向输出](final-catalog-f9b60aa.log) · [旧提交的失败](catalog-removal-before.txt) · [Chromium 图像编辑](chromium-image-edit.log) · [编辑路由断言](synthetic-edit-route.json)
