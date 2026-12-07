# #1109 已核实图片的来源复核

本地候选 `b6a293ae037b12502f1fd3cc21da180e5b2541fc`，源码树 `43b278e4eed4b8048da320e8625669e3968ad8b7`，前端树 `7871bfec83e536ec99f25704637a137af12ca9c7`。服务端用已接受任务收据中的来源核对 `get_canvas` 里的图片类型和媒体 URL。参数顺序可以不同，重复的查询字段不会通过。普通画布形状沿用既有检查。 [固定版本](pins.json) · [后续补丁](live-source-audit-followup.patch.gz) · [定向 JUnit](focused-163.xml)

原生 Chromium 等待规格板已完成并核实后，点开同一形状的「替换」菜单并通过文件选择器上传原锚图。源码和前端未注入替换回包。替换后形状 ID 保留，实际画布回复的 URL 和字节摘要改变。规格供应商原 PNG 为 `39285344e90a7dd0880c6e0578d3bac487fe57f66678f9846aaab604603187d5`，替换图为 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`。

| 原生复跑 | 目标 / 生成 / 核实落板 / 缺少 | 结果 |
| --- | --- | --- |
| 原候选 `cc3b8675`，实际替换媒体 | 1 / 1 / 1 / 0 | 错误判为完成 |
| 新候选 `b6a293ae`，同一替换动作 | 1 / 1 / 0 / 1 | 暂停，保留已经发生的生成 |
| 新候选 `b6a293ae`，保持原图 | 1 / 1 / 1 / 0 | 完成，真实规格原件同字节 |

三条 Chromium 进程全部退出 0。每条都是一次原生 Start、一次回环供应商上传及一次回环生成 POST，新增供应商费用为零。「替换」另上传一份到应用自己的本地文件服务。同期 163 项定向测试全部通过，原始四张历史付费 PNG 的 1+3 浏览器原字节回放也通过。 [修复前截图](legacy-r2/evidence/03-final-canvas.png) · [修复后截图](replacement/evidence/03-final-canvas.png) · [无替换对照](control/evidence/evidence.json) · [1+3 原字节回放](anchored-paid-originals/evidence.json)

复跑使用相邻 `same-shape-fixture/run-case.sh`，参数依次为精确 checkout、全新输出目录和 `legacy`、`replacement` 或 `control`。环境变量 `SONA_ANCHOR_PNG` 和 `SONA_LOVART_PNG` 分别指向历史已付锚图和冻结 Lovart PNG。`SONA_REPAIR_MANIFEST` 指向规格原件 manifest，`SONA_OFFICIAL_CANCELLED_RECEIPT` 指向历史正式取消报价。运行器隔离并清空浏览器与测试子进程环境，将历史账务仅作为回环夹具输入。无新正式报价、对外媒体请求或远端变更。

GitHub 原版 Gate 在独立证据分支跑过精确候选。6,589 项 UNIT 与 202 项 E2E 通过，26 项跳过。失败含主干既有 17 项及一个新增测试断言，它仍把跳过二次确认固定为三个调用参数，候选实际保留原第三位并添加参数。正式 Draft 保持原分支，测试断言已隔离修正并发起同产物复跑。 [精确托管运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47837895553) · [官方制品校验](1109-exact-47837895553.json)

测试专用后继 `d56d766a` 的定向 41/41，前端产物与 b6a 相同。原版精确 Gate 复验通过 6,590 项 UNIT、202 项 E2E，26 跳过，保留主干的 17 项失败，新增 0。此前队列参数断言已解决。官方制品校验 SHA 和 ZIP CRC 都通过。 [两轮对照](confirm-assertion-followup/both-runs.json) · [独立 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47842022851)

正式 #1109 已从 `58719544` 快进至 `d56d766a`。现为无冲突 Draft，主干仍 `9db92755`，目标提交的供应商设置 CI 通过。实际合并待主干门禁和角色签收。 [正式 Draft](https://github.com/ganjmeng/ComfyArt/pull/1109) · [目标提交 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47845616640)
