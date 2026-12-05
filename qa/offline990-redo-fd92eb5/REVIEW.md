# #990 人像重做报价回归

候选 `fd92eb5bdf228ec6fa96c500f65bfceb30ab30ec`。用同一组中英文 brief 完成三张人像后，只重做半身图。冷价格缓存下，环回 mock 记录一次价格 POST，随后记录一次 Sunburst 编辑提交。它们使用同一 `3:4`、`2k` 和单参考；正式提交引用原半身图的上传引用。

中文和英文 Chromium 测试均通过。仅绕过价格端点的反例仍完成图像重做，流量变为只见 `submit`，旧断言接受零次报价，新断言准确失败。原来的三张图和参考图保持原位置。

下图来自同一 SHA 的英文 Chromium 复跑。色块是独立的本机图片 fixture，可核对显示和重做流程。Lovart 的生成品质继续沿用同 brief 的真实证据评估。

![只重做第二张图片的聊天结果](redo-message.png)

[中英通过](cold-quote.log) · [绕过报价的断言片段](negative-excerpt.txt) · [截图复跑](redo-message-run.log)
