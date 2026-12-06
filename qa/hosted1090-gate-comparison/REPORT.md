# #1090 托管完整门禁逐项比较

同配方用 GitHub Ubuntu 22.04 运行仓库原版 `scripts/gate.sh --require-node`。安装依赖后，门禁以干净环境在仅启用回环的网络命名空间执行。两次核对被检出的具体 Git SHA、整树和 dist。只执行原脚本，真实供应商提交与费用均为 US$0。

## 正式 Draft 评审提交

`d98f10c0e048f7ee17833ebfdccff72ab182a441`，整树 `64a459bbe16c9cce99f6f6381111855685494dfd`，dist `a79837f97bd94487a14e86078a8b657502aa991e`。原版门禁退出 1，UNIT 6,544/6,575、26 跳过、5 失败，E2E 202/214、12 失败，462 项 Node 单测、TypeScript、Vite 通过。17 条失败在 suite 和用例名上逐项对应同配方主干 `9db9275`。 [正式提交 Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47602615867/job/145934035325) · [计数](d98f10c/gate-counts.json) · [匹配列表](d98f10c/inherited-failures.tsv) · [原主干失败归属](https://github.com/ganjmeng/ComfyArt/blob/d0239054067b6e1642959095e42455dd66ba0249/qa/hosted870-main-9db9275/failure-mapping.tsv)

## 完整基线组合

`29d20e8377d1f363e532e235846868c92f5b5d14` 以 `d98f10c` 为第一父，加入 #1160、#1162、#1164 的精确提交。额外唯一生产文件是 #1160 的 `bot/local_llm.py`，dist 相同。共同修改的 644 浏览器文件保留淘宝 composer 路径和本机缩略图解码断言。独立受影响测试 96 项 Python、4 项实际 Chromium 通过。 [源码和变更验证](29d20e8-focused/REPORT.md) · [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47603058303/job/145935440512)

该组合的原版门禁退出 0。UNIT 6,565/6,591，26 跳过，零失败和设置错误。E2E 215/215，462 项 Node 单测、TypeScript、Vite 均通过。正式 Draft 评审头仍是 `d98f10c`，组合通过记录绑定 `29d20e8`。 [组合统计](29d20e8/gate-counts.json) · [原版 stdout](29d20e8/stdout.log) · [Runner 配置](29d20e8/runtime.txt)
