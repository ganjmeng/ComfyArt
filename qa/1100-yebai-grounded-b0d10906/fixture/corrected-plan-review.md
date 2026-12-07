# #25 人设修订提示词受控测试

沿用候选 `b0d10906119358a977a044d1f130b6bfb05d8dcc` 与冻结简报、两轮答项、零参考、三张方向板和未选方向的停点。修订提示词明确固定的约 30 岁东亚男性、面部与服装细节、自然摄影、三个样片和封面准确文案。此轮保留原价档 Flare 文生图 2K 16:9，使用共享 `generate_image.model` 参数选型，便于在同一供应商档位比较提示词变化。生产代码和前端产物没有改动。 [钉点](pin.json) · [修订计划](creator-corrected-plan.json)

原生 Auto 在三条修订提示词上把「字标」「徽标」「商标」匹配到 Logo 类，选择 Recraft V3，请求价档为空。报价栅栏在外部调用前停住，未点击 Start。此轮对 Flare 的结果属于显式选型实验。 [Auto 路由回执](quote-dry-corrected/evidence.json)

| 回归 | 观测结果 |
| --- | --- |
| 原生 Start 本机回测 | 一次 Start 202，三条各自 SHA-256 匹配的 Flare 2K 16:9 本机提交，零引用、零上传，方向卡未选、提交禁用，无后续报价。 [回执](start-dry-corrected-explicit/evidence.json) |
| 原生 Cancel 本机回测 | 一张三行可信报价卡；一次报价请求，取消 202，Start、生成、上传、画布图数和扣款均为零。单价 US$0.04 为本机模拟。 [回执](quote-dry-corrected-explicit/evidence.json) |
| 正式报价并取消 | 一次 WaveSpeed HTTP 200，Flare 2K 16:9 单价 US$0.09，三行 US$0.27。取消 202，结束原因 `user_stop:quote_declined`。Start、生成、上传、画布图数和钱包变化均为零。 [回执](quote-official-corrected-b0d/evidence.json) · [请求记录](quote-official-corrected-b0d/supplier-ledger.jsonl) |

![修订计划的官方三项报价](quote-official-corrected-b0d/02-native-quote.png)

修订计划文件 SHA-256 `acfeebfc6c7e88aef6f9da3ab26c6a2c669c2611e22ecbcb879b1a792f077345`。三条提示词分别为 `f93faec85fc463540aabf8ef4171e4fdb19289a4cefe87bec17bb05929f1b6ee`、`7e77a307a890eef7c42cb7d02f144819aba5ee4dc8851432d63c73ed018452b4`、`40a268417d13febdd99f164999e0514d8d4cc102a7a927202ad405eee51381fe`。字节校验由 [只读计划加载器](creator_prompt_overlay.py) 执行。
