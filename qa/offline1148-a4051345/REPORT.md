# 带修饰语的产品刻字与独立字标

基线 `9db927553255a86a232e4efd698da977db7cac9e`，候选 `a405134588b0aaa0e4bc15a99b120cdf3508066e`，源码树 `6362dd720c07acaad1261f894ec6f3c24ab2cc48`。固定 #1149 在 `208d6692` 实际规划 KuroBrew 锚点时发出的提示。对主干与候选执行应用共享的 `canvas.select_model` 和 `canvas.quote_route`，使用仓库冻结目录并阻断网络。18 组在两个入口结果一致，509 项定向测试通过。

![实际选模和报价探针的前后结果](route-replay.png)

原提示在主干未锁画幅时选择 Logo 路由，锁定 3:2 后由尺寸守卫转到 Flare。候选根据同一子句中的刻印动作和承载物直接归为通用图像。独立字标、带阴影的白底设计和哑光黑底仍走 Logo。旧的跨行关系和独立句子通过对照，实体背景砖保持物件语义。较长的刻印修饰语带逗号或并列连词时维持既有保守行为。

从对应 checkout 根目录，用与仓库测试相同的 Python 环境执行 `python /path/to/route-probe.py`。同一目录放置 `planner-prompt.json`。 [逐项结果](route-replay.json) · [复现脚本](route-probe.py) · [固定规划提示](planner-prompt.json) · [同输入 Lovart 和 ComfyArt 历史实跑](https://github.com/ganjmeng/ComfyArt/blob/fb4954ebb71dd0c40bc9f21a73607450370a02a7/qa/live1149-anchored-2b113820/REPORT.md)
