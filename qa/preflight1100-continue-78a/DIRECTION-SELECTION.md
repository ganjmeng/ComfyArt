# #1100 报价前的选板来源

在固定 Chromium 反例中选择 B，并在报价与提交均误用 A。供应商替身收到的字节与 A 栏的原件一致。当前 canonical quote 已能拒绝批准后换图。选板的来源校验需要在第一次询价前完成。 [实际红例与哈希](https://github.com/ganjmeng/ComfyArt/blob/ecc63cd2b23bbbfb372d90a90e10651bc4bf2e8e/qa/preflight1100-prequote-93f/REPORT.md)

- 复用 #1156 已接受的供应商任务与画布占位绑定，以及 #1138 校验原浏览器、项目和指定 holder 的落图回执。共用生成备选契约从第一次确认的报价行建立候选，匹配真实 holder、provider task 和画布 asset。由服务端生成现有单选卡的预览，选项数量跟随实际候选。
- 用户答案通过现有归属校验后，以 run、项目、原批准、ask ID、到期时间和选择项为键保存。由共用 run 所有者在有效答案持久化后唤醒等待中的工具。Resume 使用同一持久选择，复核当前画布的 asset 和来源。
- 报价前核对内容引用和已选画布来源，最终提交前再核对一次。额度和引用各自沿用既有确认行。验证报价前换 A、报价后换 A、异 run 或项目、过期答案、修改画布资产、取消和已提交后的重放。通过用例必须在 Continue 后保留 B 的真实字节和新的最终确认。

[共用接受与回执集成](https://github.com/ganjmeng/ComfyArt/pull/1174) · [真实 Continue 数量复现](REPORT.md)
