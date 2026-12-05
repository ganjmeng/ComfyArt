# 英文问询卡的文字边缘测量

候选 `734998cf43a1248d874c7afe1b3210683da48e81`，基线 `9db927553255a86a232e4efd698da977db7cac9e`。同一 YouTube 横幅 brief 在本机 Chromium 上回放，真实供应商调用和费用均为零。

英文选项说明的内容区右缘为 347 px。可见文字结束于 345.21875 px。原来 `Range.selectNodeContents` 还返回了同一行一段宽 3.625 px 的挂起空格，把最右边缘推至 348.84375 px，触发误报。候选按非空白字符范围检查，同时保留原行高、内边距、像素间距和原生滚动条断言。测试临时取消换行后，真正的文字横向越界会触发同一断言。 [原始与候选范围](english-right-edge.json)

基线英文失败、中文通过。候选的中英文几何以及横幅两阶段 Chromium 回归 6 项全过。下面是原样截图，基线和候选文件的 SHA-256 均为 `480b0b735d9f89c0a6f990b4e64839b713ea90fd7afa0a5cfef094a05e601a5f`。 [基线结果](before.log) · [候选结果](after.log)

![英文横幅问询卡 Chromium 原样截图](en-unselected-q1-q2.png)
