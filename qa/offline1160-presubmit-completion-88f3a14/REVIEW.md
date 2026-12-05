# #1160 提交前结果的完成记录

候选 `88f3a1498be0cb06f8b7fa36528e3f1b99d2be60`，直接基于 `c7a80f5a34fddbfff2555fc31d092f6172e55aee`。共享调度在结果明确完成时更新进度。完成的报价仍会记录，提交前的错误、取消、等待批准和单图额外请求跳过仍保留原工具事件与对话记录。 [提交与打包树](revision.log)

| 场景 | 原完成记录 | 候选完成记录 |
| --- | --- | --- |
| 明确 7:5 超出横幅比例范围 | 生成图像 | 无 |
| 镜头计划仍待确认 | 生成图像 | 无 |
| 报价失败 | 生成图像、确认费用 | 无 |
| 用户取消报价或当轮无法确认 | 确认费用 | 无 |
| 单图内额外发来第二条请求 | 两次生成图像 | 只计唯一已提交的图像 |

原提交的八个断言均失败于完成记录多出的条目。候选通过 352 项定向测试，涵盖前置错误、双语拒绝、确认等待、批准、单图限制、账务和回放。两种严格范围拒绝仍保留工具错误与模型记录，模拟供应商均只收到已批准的 A。 [原测试](baseline-tests.log) · [候选测试](candidate-tests.log) · [严格范围机器记录](strict-probe.jsonl)

本机 Chromium 实测中英文横幅比例拒绝两项，均使用对应语言的拒绝文案并保持零模拟生成请求。品牌同 brief 的三段报价另通过一次复验，三次本机 Start 返回 202，模拟供应商共收到 8 个不同画板。真实供应商调用和费用为零。 [中英文浏览器日志](refusal-browser.log) · [中文请求记录](unsupported-app-ratio-zh-fixed.json) · [英文请求记录](unsupported-app-ratio-en-fixed.json) · [品牌浏览器日志](brand-browser.log) · [品牌模拟提交](brand-stage-dispatch.json) · [品牌第三阶段报价卡](stage-3-pending-card.png)

![本机 Chromium 横幅比例拒绝](banner-ratio-refusal.png)
