# #1138 与 #1156 组合的托管完整门禁

原版 `scripts/gate.sh --require-node` 在 GitHub 托管 Ubuntu 22.04 上运行。Runner 安装依赖后只启回环，使用干净环境。所有组合的生产代码和 Vite 打包树相同，`dist b71839828cf2ca18b1b480c53ac42d7f19a06246`。从 `218d965` 到 `f49eb071` 的 16 条路径为 #1162 与 #1164 的测试和夹具。从 `f49eb071` 到 `5c1552af` 仅有一个比例测试的夹具变更。 [夹具路径](ratio-fixture/gate-baseline-paths.txt) · [精确迁移段](ratio-fixture/test-change.diff)

## 第一次精简提交

`218d965033bba321ce753c3409d9cbe2d51454ed`，UNIT 6,690/6,718、26 跳过、2 失败，E2E 204/216、12 失败，462 Node 单测、TypeScript、Vite 通过，门禁退出 1。其中 13 个失败标题与主干既有失败逐项相同，另有 `test_u2_u6_cover_skills_once_registered_as_agent_plan[animated-poster]`。轮次批准、模型显示和账务的定向 Chromium 用例已另行通过。 [运行与报告](https://github.com/ganjmeng/ComfyArt/actions/runs/47599914990/job/145925510775) · [门禁计数](218d965/gate-counts.json) · [主干 17 项归属](https://github.com/ganjmeng/ComfyArt/blob/d0239054067b6e1642959095e42455dd66ba0249/qa/hosted870-main-9db9275/failure-mapping.tsv)

新失败来自旧夹具要求动态海报还没有注册为 `agent_plan`。复用了原 #1174 的同一段测试逻辑，只在配置尚未注册时模拟注册。保留用户比例、提示和媒体实际像素断言。原测试重现 1 失败、1 通过。精简修订 `2faf44c1` 的完整比例套件 687/687。独立复审验证已注册的动态海报和模拟注册的 CRT。 [修复前](ratio-fixture/ratio-fixture-before.log) · [修复后](ratio-fixture/ratio-fixture-after.xml)

## 修订候选上的精确 Chromium

`5c1552afaaed910171957c255cc7322f53a6867d` 通过 4 秒和回执六项，以及 Lovart 同答项 6 秒一项。使用本机替身和实际浏览器。账务和素材归属沿用冻结结果，真实服务商支出为 US$0。 [4 秒和回执 JUnit](5c1552-browser/4s.xml) · [6 秒 JUnit](5c1552-browser/6s.xml) · [重放](../offline1138-82b-combined-218d965/REPLAY-CONTRACT.md)

![同 Lovart 选项，精确修订候选的本机 6 秒画布](5c1552-browser/full-canvas.png)

## 离线测试修复叠加前后的区别

`f49eb071802525cae718bf2beb5c39a518a5282f` 加入 #1162 和 #1164 后，13 个来源于主干的失败全部消失。原版门禁仍退出 1，UNIT 6,691/6,718、26 跳过、只剩同一条旧比例测试，E2E 217/217、TypeScript、Vite 和 462 Node 单测通过。随后只迁移比例夹具，得到上述实际 Chromium 通过的 `5c1552af`，同提交原版完整门禁退出 0。 [叠加测试夹具的托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47600352665/job/145926890178) · [该次统计](f49eb071/gate-counts.json) · [修订候选托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47601179179/job/145929502881)

## 修订提交的完整门禁通过

`5c1552afaaed910171957c255cc7322f53a6867d`，整树 `59ab1981d0c1fd8d658a5176aeacd1ce6a965f42`，dist `b71839828cf2ca18b1b480c53ac42d7f19a06246`。Ubuntu 22.04、内核 `6.8.0-1073-azure` 的原版门禁退出 0。UNIT 6,692/6,718，26 跳过，零失败和设置错误。E2E 217/217，462 项 Node 单测、TypeScript 和 Vite 均通过。作业只使用回环，真实服务商提交与费用均为零。 [固定统计](5c1552-hosted/gate-counts.json) · [原版 stdout](5c1552-hosted/stdout.log) · [宿主信息](5c1552-hosted/runtime.txt) · [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47601179179/job/145929502881)
