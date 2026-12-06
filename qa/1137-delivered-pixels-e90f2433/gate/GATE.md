# #1191 原版门禁

两个托管作业采用原版 `scripts/gate.sh hosted911 --require-node`，在无外网的网络命名空间运行，使用提交验证的同一前端树 `5ed2ef5239ca374d7ea717cb6c45b8a3047cdc37`。前端产物树与 Chrome 版本均记录在机读文件中。 [完整托管运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47714288960) · [机器记录及原始归档指纹](GATE.json)

| 验证提交 | 门禁退出 | Python 单测 | 浏览器 E2E | Node |
| --- | --- | --- | --- | --- |
| 精确候选 `e90f2433` | 1 | 6,521 通过，26 跳过，5 失败 | 202/214 | 462 |
| 候选叠加 #1160/#1162/#1164 `de930b9f` | 0 | 6,542 通过，26 跳过 | 215/215 | 462 |

精确候选的 17 个失败测试名与参数逐项匹配公开主干 `9db92755` 的 #870 基线。两次完整门禁都通过类型检查与生产构建。叠加共享修复的结果只对应同产物集成提交。 [精确候选运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47714288960/job/146286833764) · [共享集成运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47714288960/job/146286833520) · [与主干一致的失败清单](same-as-main-failures.tsv) · [#870 基线](https://github.com/ganjmeng/ComfyArt/issues/870)

| 集成门禁 Before/After | 集成门禁游戏视觉 |
| --- | --- |
| ![Before/After 原生落图](before-after-placed.png) | ![游戏视觉原生落图](game-art-placed.png) |

#1191 仍在 Draft，后续发布需要共享依赖进入主干和正式签收。 [修复 PR](https://github.com/ganjmeng/ComfyArt/pull/1191)
