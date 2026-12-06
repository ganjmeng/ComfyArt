# #1189 共享提交与账务修复

草稿 #1189 叠在 ACP 草稿 #1156 上。初版 `7c204f10` 的定向测试为 84 通过、1 跳过。独立复核发现配置供应商的提交及报价归属有两处需要补齐。 [草稿 #1189](https://github.com/ganjmeng/ComfyArt/pull/1189)

- 提交前核对 Local 轮次。配置 Replicate 的主路由及备选路由都走最终授权检查；询价期间 Stop 时供应商提交为零，主路拒绝后 Stop 时拦下备选提交。供应商回应不确定时继续保留计费未知。红绿测试均使用本机供应商替身。 [提交控制结果](REPORT.md)
- 用量按实际接单的 WaveSpeed 模型计。关联的账本和 Usage 复用同一快照。模拟主路报价 US$0.07、接单方报价 US$0.04 时，记录 US$0.04。另验确认的零价和无报价。 [计量红绿](price-green.log)

正式草稿头 `9278050e1493221e6216ab9c12b72f4b07ba58c1` 的 10 项针对性回归和 108 项相邻测试通过。同前端树叠加 #1160、#1162、#1164 的 95 项测试通过。外部供应商请求及新增媒体扣费均为零。 [精确头全量门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47707739469) · [共享兼容性](../1155-local-shared-compatibility-0b9d0fb/REPORT.md)

## 原版门禁基线与组合

旧头 `7c204f10` 的门禁退出 1，UNIT 6,602 通过、26 跳过、5 失败，E2E 203 通过、12 失败，Node 463，TypeScript 与构建通过。17 个失败节点与 #870 裸主干基线的名称和参数逐项一致。 [旧头作业及归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47706584098/artifacts/16011908647) · [#870 失败映射](../hosted870-main-9db9275/failure-mapping.tsv)

当前草稿头 `9278050e` 与叠加 #1160、#1162、#1164 的 `1a2388bc` 分开运行原版全量门禁，前端树均为 `31189d7`。草稿保持当前基线和依赖，正式签收待验。 [精确头](https://github.com/ganjmeng/ComfyArt/actions/runs/47707739469) · [共享集成](https://github.com/ganjmeng/ComfyArt/actions/runs/47708362202)

精确头 `9278050e` 门禁退出 1，UNIT 6,612 通过、26 跳过、5 失败，E2E 203 通过、12 失败，Node 463，TypeScript 与构建通过。归档逐项核对，失败用例名及参数与 #870 裸主干和旧头 `7c204f10` 均为同一组 17 项。修复后的 10 项新增 UNIT 通过。 [精确头日志](https://github.com/ganjmeng/ComfyArt/actions/runs/47707739469/artifacts/16011454483)

同产物集成 `1a2388bc15883b5dd76a03940538d33ae385c394` 通过原版门禁，退出 0。前端树 `31189d7d05f9858db888eb39f93776bfb92dfe96`。UNIT 主组与浏览器组 6,589 通过、26 跳过，串行补项 44 通过，E2E 216/216，Node 463，TypeScript 与构建通过。该门禁绑定叠加三项共享修复的源码。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47708362202/job/146268018341) · [完整日志归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47708362202/artifacts/16012773582)
