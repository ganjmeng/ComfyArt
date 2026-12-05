# #911 托管 Ubuntu 完整门禁

GitHub Actions 在标准 Ubuntu 22.04 Runner 上完成原版 `scripts/gate.sh hosted911 --require-node`，退出码 **0**。运行固定检出 `ede08248c3f88365977324b5c628da123011c10f`，校验源码树 `775b50822712433c054a8c81367c97140a29970c` 和 `dist` 树 `dc3be69a8b72847844956284496a2c96b6767f76`。工作流提交是 `a66ac343f692cc1265934ab7f2f849bac9faeed2`。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47575440032/job/145847568426) · [原版门禁输出](stdout.log) · [运行时版本](runtime.txt)

测试以普通 runner 用户运行。独立网络命名空间只启用回环接口，依赖安装和日志上传在门禁运行之外。内核为 `6.8.0-1073-azure`，Node 为 `24.22.3`，Python 为 `3.12.16`，Playwright 为 `1.62.0`，Chrome 为 `158.0.8127.88`。TypeScript 和 Vite 通过，UNIT 门禁记录 462 条 Node 用例。 [测试统计](gate-counts.json) · [异常清单](gate-exceptions.tsv)

| 同一源码树 | UNIT 通过 | UNIT 失败 | UNIT 跳过 | E2E 通过 | 完整退出码 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 托管 Ubuntu 22.04 | 6,679 | 0 | 26 | 217 | 0 |
| 原 Cloud 环境 | 6,671 | 4 | 30 | 217 | 1 |

两次 UNIT 均收集 6,705 项、设置错误均为零。托管 UNIT 的 pure 子集多 4 项通过，对应原 Cloud 的 4 个 SVG 隔离失败。浏览器子集另有 4 项由跳过变为通过。 [本地完整基线](https://github.com/ganjmeng/ComfyArt/blob/55d97831634437ea9a1061834cab3d86f1df8322/qa/offline911-aggregate-ede0824/REPORT.md) · [UNIT pure](UNIT.pure.log) · [UNIT 浏览器子集](UNIT.pw.log) · [UNIT 串行](UNIT.serial.log) · [E2E pure](E2E.pure.log) · [E2E 串行](E2E.serial.log)

同一托管作业的浏览器将 1024×1824 游戏美术模拟图与 1920×1080 前后对照模拟图放入画布。原始 Actions 证据压缩包为 `15956506808`，SHA-256 已核对。真实供应商调用和费用均为零。 [游戏美术截图](game-art-placed.png) · [前后对照截图](before-after-placed.png) · [压缩包 SHA-256](artifact-sha256.txt)
