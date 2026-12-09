# #911 · SONA Mini 2 外部技能修订回放

固定候选 ab6da06a50644787b1e5e27419661d9d5a36d3b6，tree e69c406ae9934865f3b4efdd5d29a2d10b02ae94，dist 7351364bed6c46eb7be4e45ab30eed365c72a7c1。使用上一次失败回放的原 ZIP、原提示词和原参数，包括「禁止生成媒体」。Chromium 1/1 通过，33.74 秒。

真 DeepSeek 通过一般技能导入和 Composer 入口读取技能，核对画板，通过共享工具添加径向渐变椭圆和浅灰纸底矩形并导出。服务端终止事件为 done，原生交付自检通过，已导出 1 个、在实际画布验证 1 个、生成 0 个、缺失 0 个。导出后真实检查两次读取原画板，模型未再次发起编辑。五次 HTTP 200 的供应商语言账务共 US$0.002835948。图片外传、媒体报价、媒体上传、媒体提交均为 0。[回执](receipt.json) · [终止事件](terminal-self-check.json) · [JUnit](browser.xml)

1280 × 720 原生导出与冷重开后工具栏下载均为 SHA-256 0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6。保留原商品影像、原资产、原图层以及 17 层可编辑文字。6,760 个修改像素全部在批准范围内，商品、右边距和调整区外像素差均为 0。同摘要已归档对照中，阴影尾部与环境纸底的亮度差中位数由 27.07 降至 11.26。[差异回执](pixel-difference.json) · [区域测量](shadow-screen.json)

![真实 Composer 工具活动、成功回复与可编辑画板](screens/after-canvas.jpg)

![冷重开后的原生 PNG 1× 导出](screens/toolbar-png-1x.jpg)

![同一画板的中性灰基线、旧线性试验和现有径向修订](screens/sona-shadow-detail.jpg)

两张应用截图的余额来自本地媒体桩。供应商账务见实际语言调用回执。第三张是此前已归档的视觉对照，径向结果的 SHA 与此次真实回放一致。

## 复跑

复用既有 SONA 原照片、neutral 归档和已归档的 SONA 测试辅助代码。依赖路径可用 SONA_FIXTURE、SONA_BASELINE_OVERRIDE 和 SONA_PHOTO_OVERRIDE 指向本机相应目录或文件。以精确干净检出、本机新证据目录和已有授权的文本模型绑定文件作为 fixture/run.sh 的三个位置参数。完整照片及新导出 PNG 均在隔离运行目录内核验，随证据保留摘要和截图。已有字节相同的画板 PNG 通过原验收归档复用。
