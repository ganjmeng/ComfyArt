# #41 潦草蜡笔画风，当前主线原件回放

当前公开主线 `9db927553255a86a232e4efd698da977db7cac9e` 在原生 Chromium 通过，源码树 `6c5662f159610ab2b9987ed839bb383d95eea6c5`，前端树 `74d0b8fd4e5b19d719248280999ebab5097191b7`。从技能广场进入对话后上传冻结参考图。构图比例、纸面底纹和笔触色彩三个字段均为零预选，均提供可编辑的自填框。提交冻结选择 3:4、暖米白细纹纸、干黑蜡笔线加赭黄点缀。 [回执明细](EVIDENCE.json) · [Chromium 结果](browser.log)

![冻结问询首屏，完整三题与可编辑状态见回执](01-three-editable-questions.png)

页面显示一行报价，单次 Start 收到 HTTP 202。供应商替身收到一条 Flare Edit 生成请求和一次引用文件上传，引用与原图 SHA-256 一致。单张成片落图后正常结束，自检预期 1、生成 1、落图 1。自动继续请求为零。界面报价 11 积分和余额由本机夹具提供。 [参考源、报价和结束状态](EVIDENCE.json)

![第二步单张报价](02-one-quote.png)

当前画布交付文件按签名确认是 `image/png`，实际像素为 **1664×2224**，未缩放为名义 1536×2048。SHA-256 `7a70828ca67ba8ba3dfb0a862041539be8495a47fb85403aef8ce6abc962586c`，与历史供应商 PNG 逐字节相同。 [同字节归档原件](../pr1132-f612bcb6/ws_dd721c67a4dd_0.png)

![当前主线原生画布的原参考与落图](03-native-placement.png)

#1132 的历史获批生产运行固定在 `f612bcb6b9cecf5e8dd2f4f570f8cba5712ef84f`，历史记录支出 US$0.1035。此次通过本机替身回放这次历史生产原件，新费用和真实供应商调用均为零。

## 本机复跑

在固定主干检出的根目录运行下面的命令。用实际检出路径替换 `/path/to/review-assets`。需要项目 pytest、Playwright 依赖、`/usr/bin/chromium`、C 编译器及回环 TCP。脚本加载归档中的 #30 共用浏览器夹具，使用空环境及新的 HOME。可以通过 `COMFYART_REPLAY_PYTHON` 指定测试虚拟环境的 Python。

```sh
bash /path/to/review-assets/qa/1132-current-main-9db92755/fixture/run.sh /tmp/crayon-41-fresh-output
```

该入口在原冻结主干复验通过。脚本直接断言画布下载为原始 1664×2224 PNG 且与历史原件二进制相等。 [可复跑脚本](fixture/run.sh) · [复验日志](fixture/browser.log)
