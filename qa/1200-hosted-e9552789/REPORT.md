# #31 托管门禁的热目录夹具修复

`e9552789` 的 268 项 E2E 与 462 项 Node 通过，唯一失败是新加的 Pose Fission 用例。托管进程已有模型目录，显式 Nano Banana 2.1 只能按比例生成，无法满足精确像素，报价按既有规则拒绝。早期局部用例在冷目录错误地把它写成能报价。 [原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47767433255) · [失败详情](unit-red.log)

`5a3c68a5` 只修测试。热目录的 Pose Fission 用固定真实目录验证无法交付 1536×2048 时拒绝报价、零派发。Clothing Swap 保留显式编辑的正向报价与派发一致性。定向测试 452 项、PR 标准 CI 通过。 [定向日志](draft-targeted.log) · [标准 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47770440188)

`5474be21aea972c334dabae8681dec23d7beaee8` 与 `e9552789` 的生产文件和 dist 一致，只有测试变化。同一原件浏览器证据沿用 `e9552789` 的 3 项原生回放，新增同提交定向 580 项通过。 [真实原件回放](../1200-explicit-skill-routing-e9552789/REPORT.md) · [集成定向日志](integration-targeted.log) · [最新原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47770482556)
