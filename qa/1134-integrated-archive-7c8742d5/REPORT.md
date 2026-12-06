# #42 AURA·K 封面原件回放

在干净检出 `7c8742d50831c3a5e8e276fdf314fe6c2ad1cf65` 上使用原生 Chromium 通过，测试用时 9.74 秒。源码树是 `4485c086a1a51e352d23c02d3c93e88236a4984e`，前端树是 `fae6fa0916eb446d2f0a700996c68e1d59e00cae`，与 `e493c118` 一致。回放从已有历史未付款会话的只读副本复开，保留原 brief 和选择，在同一聊天发送冻结补充。 [浏览器日志](release-replay/browser.log) · [JUnit](release-replay/browser.xml)

![原生报价卡的一张 16:9 2K 封面](release-replay/02-native-quote.png)

浏览器显示一条 16:9、2K 报价行，Start 响应 HTTP 202。本机供应商替身接收一条 Flare 文生图请求。引用上传、外部请求、真实费用和自动继续均为零。流程在单张封面落图后结束，交付自检 `expected=1`、`generated=1`、`placed=1`、`pass`。本机余额接口未模拟，返回 HTTP 405。 [同聊天补充](release-replay/01-same-chat-supplement.png) · [完整结构化回执](release-replay/evidence.json)

![真实历史原件经应用交付后的画布](release-replay/03-delivery-canvas.png)

替身返回历史真实供应商原件，2560×1440，SHA-256 `778bef55cb9443850c4de9d30d5f88b3a6c195bc30a0006f50c8c85c49111e32`。应用交付 PNG 为 2048×1152，SHA-256 `a597ac7f44a6f2da72202555e08ccd3e65faf288c371d2db6fb0bac07adaca9c`。与历史交付逐字节相同。刷新后，同一画布 shape ID 的 PNG 下载相同，且浏览器重新解码显示。 [交付 PNG](release-replay/cover-delivered.png)

![刷新后原生浏览器再次显示封面](release-replay/04-after-refresh.png)

在本机使用 `bash /workspace/scratch/comfyart-42-integrated-browser/run.sh /tmp/aura-42-fresh-output` 可重放。脚本使用只读原件和未付款会话来源、清空继承环境变量并限制为回环网络。 [夹具](fixture/replay.py) · [源码、冻结数据与原件指纹](fixture/CASE.json)
