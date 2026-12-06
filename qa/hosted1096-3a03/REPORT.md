# #1096 原版门禁与同产物对照

托管 Ubuntu 22.04 先安装依赖，原版 `scripts/gate.sh --require-node` 在仅本机回环的网络中运行。正式候选 `3a03eb76`，基线组合 `5771fc36` 叠加 #1160、#1162、#1164。对照 `b87c295` 再把 #1160 的不支持比例测试从已迁到阶段计划的横幅，改为继续使用固定类型输出的 Product Website。测试断言依然通过 7:5 请求核对提交前拦截、零提交、零价和零完成步。三者的前端打包树都是 `beca1a027a80cf6b81d67917345eb996fc0692bc`。该测试兼容改动只在对照组。

| 源码 | UNIT 通过 | UNIT 跳过 | UNIT 失败 | E2E 通过 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 裸主干 `9db92755` | 6516 | 26 | 5 | 202/214 | 1 |
| 正式 Draft `3a03eb76` | 6563 | 27 | 5 | 202/214 | 1 |
| 原夹具组合 `5771fc36` | 6582 | 27 | 2 | 215/215 | 1 |
| 同产物对照 `b87c295` | 6584 | 27 | 0 | 215/215 | 0 |

正式候选的 17 条失败与裸主干的阶段、lane、测试名逐项相同。正式与两个组合均通过 TypeScript、Vite 和 462 条 Node 检查。原夹具组合另外出现一次 Claude Code 第五次模拟提交用例失败，同产物对照本机两轮复跑各 3 条均过，完成的原版对照也通过。此处记录为一次观测到的偶发失败。

独立 13 条入口、双语和旧类型替换用例通过。另一批 10 条 Chromium 包含旧疑点、21:9 正例和等待实际 1:1 请求的回滚反例。对照改动后的 74 条定向测试包含阶段交付、提交前拒绝和超时重试。真实 HTTP 恢复与四条业务 Chromium 回放见当前候选报告。实际画质、账务与同提交签署待验。

[正式作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47612692929/job/145965715113) · [原夹具组合](https://github.com/ganjmeng/ComfyArt/actions/runs/47612692929/job/145965715283) · [对照作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47613619469/job/145968663913) · [主干作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47589009523) · [正式统计](exact.json) · [对照统计](compatible-combo.json) · [业务及恢复证据](../offline1096-3a03-banner/REPORT.md)
