# 共享报价跨阶段去重与退款重试

候选 `31029f3216d9084c1c73b5aec78ee6dc10dcd684`，首个候选 `4078f1821b635170fcb46fbcfe44adfbf1c04c78`，主干基线 `9db927553255a86a232e4efd698da977db7cac9e`。本机只使用合成夹具，真实供应商调用及费用均为零。

独立复审依次提交 `[Alpha, Beta]`、`[Gamma]`、`[Alpha, Delta]`。首个候选在第三阶段给早已生成的 Alpha 再次报价，重新确认后也会重新提交。连续运行与从断点重建后均能复现。当前候选将已使用的画板身份保存在既有报价账本中，第三次报价只包括 Delta。两种运行方式都只提交 Alpha、Beta、Gamma、Delta 各一次。已有旧检查点缺少身份历史时，仍可使用原有剩余批准并通过明确的新报价重新授权。 [独立复现](independent-before.log) · [独立复验](independent-after.log)

真实 Chromium 使用同一品牌 brief 和同一故障输入，在第三阶段故意再次提出首阶段画板。首个候选的卡包含 5 项，回归在按下第三次 Start 前截获。当前候选的卡只有 4 项，三次 Start 前 POST 累计分别为 0、1、4。最终共发送 8 条不同画板的模拟 POST。 [报价卡记录](brand-stage-cards.json) · [真实模拟请求](brand-stage-dispatch.json) · [前后浏览器结果](chromium-after.log)

| 首个候选 | 当前候选 |
| --- | --- |
| ![同一输入的第三阶段旧卡，含 5 项](stage-3-before.png) | ![同一输入的第三阶段新卡，含 4 项](stage-3-after.png) |

316 项定向通过。退款继续回原账本，通过已用报价拦下的重试不计生成进度。显式新报价及 Start 可以重新授权原画板。 [定向结果](combined-31029f3.log)

本机回放覆盖 #911 的阶段报价与恢复。Lovart 相同 brief 的真实产物、尺寸与费用继续在 #911 台账核对。
