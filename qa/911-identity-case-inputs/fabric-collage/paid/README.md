# #911 布艺拼贴真图留证

冻结 brief 的 ComfyArt 端已在 `e436dda8bceb736966d9cf3cea8ae04767146789` 实付出图，唯一任务 `5d03e67a05e649f19e6b0443d6a67870`。净扣 US$0.045，零引用、零上传、零外部 LLM 调用，未追加任务。供应商原始 PNG 实测为 1024×1024，与原生画布下载文件逐字节一致，SHA-256 `a4451877cd88dfa9bef0930cc455d08d42ff8d32bab6af59e8e57118c0dc3085`。Lovart 同 brief 成品仍待补。[冻结简报](fixtures/case.json) [PNG 原件](raw/supplier-original.png) [净扣回执](receipts/live-net.json)

![同案布艺拼贴真实输出落在原生画布](screens/live-native-canvas.png)

![两张 ComfyArt 历史展陈图与本案实付原件](screens/real-and-historical.jpg)

## 原件审图

书封中央、背景木纹与左上光明确。左上靛蓝丹宁有斜纹，右上焦糖灯芯绒有竖向凸棱，左中米白粗针织可读出线圈，左下橄榄粗织片有粗细交叉，右下酒红格纹棉保持经纬。材料边缘的针孔、线穿过接缝、细小毛边和书的投影在 1× 下可辨。中央标签正确拼出两行 `THREAD` 和 `& WOOL`，字形深色连贯。按墨蓝字素的近似范围，1024 px 原图两行分别约高 32 px 和 33 px，半尺寸下仍可读。

书封包围框约宽 58%、高 77%，面积估计约 44%。视觉重心明确，严格按面积解释六成会有出入。右侧剪刀尖在画外。当前评审覆盖 ComfyArt 的原件真图、尺寸、五种布料、针脚、光照和文案。两张历史图片的来源均为 ComfyArt，分别用于展陈金标与上架封面的追溯。

## 费用及回放字段

| 核对项 | 字段或路径 |
| --- | --- |
| 实际运行、源树、前端构建 | `live-net.json` 的 `pins`，候选只应用 #1207 共享续租补丁，构建树 `74d0b8fd4e5b19d719248280999ebab5097191b7` |
| 冻结 brief、零参考 | `caseId`、`briefSha256`、`references`，`fixtures/case.json` 保存原文 |
| 先前官价和原生取消 | `initialCancelReceipt` 指向 `official-cancel.json` 的原始 SHA-256，该回执的 `supplierPrice`、`cancel`、`stop` 记录一个 1k 方图报价及停机 |
| 当次新官价及单次原生确认 | `nativeQuote`、`start`，供应商流水含 `initial_native_price` 与 `post_start_price_recheck`，两次均为 US$0.045 |
| 唯一真实任务、真实原件及原生画布 | `task`、`providerSubmits`、`supplierOriginal`、`canvasSha256`、`actualPixels` 和 `exactPhysicalSize` |
| 净扣与本地任务账本 | `observedWalletDeltaUsd`、`spendUsd`、`ledgerStatus`，浏览器测试验证原生 Usage 恰有一行 `done` 且金额 US$0.045 |
| 未越过费用和媒体范围 | `providerUploads`、`laterSubmits`、`externalLlmCalls`，媒体边界拒绝五种变更场景 |

![实际官价的一行布艺计划](screens/official-quote.png)

![同一原生卡取消后的空画布](screens/native-cancel.png)

原主干在本地 105 秒替身回放中只记录启动时续租，长等待断言失败。候选同一范围等待 105.001 秒，六次续租均持有，唯一替身任务返回并落板。两次替身使用本地模拟供应商，未用于视觉评审。保留原主干失败 JUnit、共享补丁及候选通过 JUnit。[失败记录](receipts/shared-wait-main-red.xml) [修复后记录](receipts/shared-wait-candidate-green.xml) [持锁记录](receipts/shared-wait-candidate-ledger.jsonl) [实付运行记录](receipts/live-browser.xml) [供应商请求流水](receipts/live-supplier.jsonl)
