# #1109 本地窄版与可验证交付

候选 `cc3b86759336e002631ae3caacdc6bd1ee217406`，源码树 `e445c63c8bb4560ccc083b8f87f4f7520d886d22`，前端树 `7871bfec83e536ec99f25704637a137af12ca9c7`。从既有 `94dcc27` 同步提交起步，其双亲为正式 Draft `58719544` 与主干 `9db92755`。引入 PNG 原字节修复、长等待续租、通用已确认任务与落板收据、单来源约束和锚图与最终交付分计。只有 Product Website 的现有设置开启单来源契约。当前前端与前一针 `75d3b7db` 相同。 [提交固定值](pins.json) · [完整源码差异](narrow-code-review.patch.gz) · [交付验证尾提交](delivery-proof-followup.patch.gz)

| Chromium 上传规格板回放 | 自检目标 / 生成 / 核实落板 / 缺少 | 界面结论 |
| --- | --- | --- |
| 实际回来的一张使用原字节，提交任务和落板收据一致 | 1 / 1 / 1 / 0 | 完成 |
| 浏览器完成回报里的任务 ID 被测试夹具换成其他本地任务 ID | 1 / 1 / 0 / 1 | 暂停，确认的供应商生成仍保留 |
| 验证通过后，完成审计的浏览器回复缺少画布快照 | 1 / 1 / 0 / 1 | 暂停，保留已知生成 |

三例都通过原生报价卡及一次 Start，只有一次回环上传及一次回环编辑 POST，无外部费用。画布上作为测试输入的规格 PNG 保留 `39285344e90a7dd0880c6e0578d3bac487fe57f66678f9846aaab604603187d5`，尺寸 2560×1440。测试通过修改回环浏览器回包触发错误，验证的是服务端证据与完成判断。 [匹配对照](control/evidence.json) · [任务不符](wrong-task/evidence.json) · [画布验证不可用](unavailable-canvas/evidence.json)

测试同时覆盖上传来源的已提交消费者在 Continue 后匹配原浏览器、持有人、任务与已成功记账的记录。缺少持久付费记录时不会降级为普通等待。在上传前续跑的 Chromium 用例里，用户通过真实继续按钮恢复同一原始引用。

同一修订的 368 项定向测试全部通过。真实供应商四张历史 PNG 的 1+3 Chromium 回放退出 0，两个 Start、四次回环 POST 和三次原锚图上传，三个最终区块全部获核实。独立上传 Continue 回放同样退出 0，一次 Start 和三个同一原文件的编辑，最终三张获核实。四张历史原图回放包含初版规格图，规格内容验收对应上方独立修复原件。 [定向 JUnit](focused.xml) · [1+3 原字节回放](anchored-paid-originals/evidence.json) · [上传继续回放](uploaded-continue/evidence.json)

复跑使用本目录的 `negative-fixture/run-raw-replay.sh` 和同目录 `spec-historical-quote-loopback-input.json`。依次提供 checkout、全新输出目录、`pins.json`、冻结的 Lovart PNG、实际付费 SONA 锚图、付费规格原件 manifest、明确标为回环测试输入的历史取消报价转接文件。`SONA_PROOF_FAULT` 接受 `control`、`wrong-task`、`unavailable-canvas`。脚本使用清空环境和回环限制。历史正式报价文件保留旧提交及真实回执。 [回环测试输入](spec-historical-quote-loopback-input.json)

精确定向测试 368/368。浏览器正向四张同 SHA 原件、上传后 Continue 和三条交付验证用例共 5/5，均为零外部生成。 [定向 JUnit](focused.xml) · [先锚后扩展](anchored-paid-originals/evidence.json) · [上传继续](uploaded-continue/evidence.json)

完整托管门禁、默认真实规划器的锚图尺寸与选模仍需独立验收。此次只建立本地发布候选，未更新正式 Draft 或主干。

原生替换图片会保留形状 ID，后续修订增加了对当前媒体来源的证据核验。 [最终来源审计与原生复跑](../1109-narrow-final-source-b6a293ae/REPORT.md)
