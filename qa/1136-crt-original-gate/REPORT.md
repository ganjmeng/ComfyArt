# #43 PULSE-84 全量门禁与真实画面范围

正式候选 `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e`，前端树 `0d1975644a8b1aef41d647eecd92fda4b1ddef46`。从该候选干净合入共享修复 #1160、#1162、#1164 得到同前端产物源码 `fadd861a76b2e9e4a4023e780c16c7a1c5a6529c`，源码树 `e1672687efc6f71d42735279f5e97dfa5fdb30de`。

## 正式候选验证

工作流头 `0040958b419d23dcd5b4cd22e53e28266358a86d`。原版门禁退出 1。UNIT 主组与浏览器组 6,513 通过、26 跳过、4 失败，串行补项 43 通过、1 失败，E2E 203 通过、12 失败。Node 462，类型检查与生产构建通过。 [全量门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47702959551) · [日志归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47702959551/artifacts/16010792381)

归档的 4 个 UNIT、1 个串行补项和 12 个 E2E 失败用例，与裸主干 #870 基线逐个核对名称及参数，17 项完全相同。 [主干失败映射](https://github.com/ganjmeng/ComfyArt/blob/d0239054067b6e1642959095e42455dd66ba0249/qa/hosted870-main-9db9275/failure-mapping.tsv)

## 同产物集成验证

工作流头 `78f90fddd93f271968a6edfdbf28f09cdf6dbb1c`。Ubuntu 22.04 原版门禁离线退出 0。UNIT 主组与浏览器组 6,533 通过、26 跳过，串行补项 44 通过，E2E 216/216，Node 462，类型检查与生产构建通过。 [全量门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47703083417) · [日志归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47703083417/artifacts/16010478421)

## 冻结视觉交付

Lovart 真图为单张 2048×1536。画面保留弧形 CRT 边缘、硬像素抖色、层叠窗口、经典绿色磷光、清晰的示波器及 16 步音序器，PULSE-84 合成器在画面上可辨。右侧冻结条件包括品牌文字、无工具签名、界面语言一致、小尺寸仍可分清主体与波形。 [双侧冻结用例](../911-visual-cases/CASES.json) · [Lovart 原图](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png)

ComfyArt 一次原生 Start 的单张 4:3 交付已通过替身回归。WaveSpeed 4:3 单张官方只读报价为 US$0.10。当前右侧真实成品、任务回执、实际扣费与正式签收待验。本次门禁零新增媒体费用。 [浏览器回执](../offline1136-fullapp-aggregate-f8f18d4/crt-exact-evidence.json)
