# #23 晨屿咖啡三方向板的原生官方报价

冻结实答 A/C/A 为官网首页 21:9 宽屏、品牌只用字文、CTA「立即尝鲜」。Lovart 支付 15 积分后交付一张 1344×2016 三方向原板，停在零预选的方向卡。21:9 是选向后的最终横幅规格。 [左侧原件和冻结代码回放](../1096-morning-isle-board-and-replay/README.md) · [首阶段逐项审图条件](visual-review.json)

精确 Draft `3a03eb76` 采用固定规划回包，浏览器原生第一次报价给一张无参考图的 2:3 方向板。WaveSpeed 实际 Flare Text-to-Image 档位 2K、2:3，官方一次价格 HTTP 200 为 **US$0.09**，原生确认卡显示 9 积分。使用同一张卡取消，HTTP 202 后暂停，停止原因为 `user_stop:quote_declined`。0 提交、0 上传、0 产物、0 第二阶段、0 钱包变化。本轮结果限报价和取消。 [供应商回执](official/evidence.json) · [供应商线计账](official/supplier-ledger.jsonl) · [Chromium 测试](official/browser.xml)

![晨屿三方向板的一次真实报价](official/02-native-quote.png)

![已取消报价后的原生界面，余额区域遮挡](official/03-native-cancelled.png)

后续真实图从首次 Start 到方向卡停手，审查三案差异、包装一致性、海风质感与品牌文案可读度。保留已冻结原板与答项。 [本轮验收条件](visual-review.json)

复现用 [Chromium 夹具](fixture/test_morning_quote.py) 和 [环境运行脚本](fixture/run.sh) 验证源码、tree 和 dist。现有组件依赖 [#1096 冻结回放](../offline1096-3a03-banner/REPORT.md) 与 [共享只读报价传输](../1109-sona-specification-repair-b53bd57/fixture/quote_transport.py)。默认实例在独立临时目录运行。官方模式仅由操作者提供受保护的凭据文件路径。

运行时依次指定精确候选工作树、新输出目录和 `dry`，使用已安装仓库测试依赖和 Chromium 的 Python。
