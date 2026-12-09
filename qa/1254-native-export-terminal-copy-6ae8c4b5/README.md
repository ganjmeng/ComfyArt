# #1254 · 原生导出末句与冷重开

基线 c623efe5259d14b3224b5fe42a200aea316cf9fb，候选 6ae8c4b54d546113f2218e8718a37f1db62b9ce9，候选 tree fd4fa4fe2821ab819bc3bd7a6f7f50051c3374ba。两版使用同一已归档实付 A/B/C、同一完整 UUID 和实际 Composer。回环脚本刻意发出完整交付末句，浏览器和应用端负责真实工具调用、自检、持久化及显示。

| 模型选择或工具回执 | 终态 | 候选实时与重开的聊天结果 |
| --- | --- | --- |
| A+C 错板 | 暂停，已核实 A，缺 B | 显示核实数量及缺件 |
| 只有 A 的回执 | 暂停，已核实 A，缺 B | 显示核实数量及缺件 |
| 无任何导出回执 | 暂停，已核实 0，缺 2 | 显示核实数量及缺件 |
| A+B 正确 | 完成，已核实 2 | 显示正确完成末句 |

基线三个失败场景仍显示脚本的完整交付末句。候选保留原有错误终态卡，并通过全新 Chromium 的历史对话实载验证三条失败消息和一条成功消息。复开的 A/B/C 工具回执和 2560 × 1440 PNG 与已归档字节相同，部分完成场景已验证的 A 文件可继续读取。模型和媒体全部回环，账务及媒体操作为 0。

![同一 A+C 反例冷重开，旧版的错误交付表述和新版准确缺件提示](screens/cold-reopen-baseline-vs-fix.jpg)

[旧版完整截图](screens/baseline-wrong-ac-cold.jpg) · [新版完整截图](screens/wrong-ac-cold.jpg) · [A+B 冷重开](screens/correct-ab-cold.jpg)

英文候选独立用新 Chromium 复跑 A+C、零回执及 A+B，保留正确成功末句。错误提示分别为 “Verified 1, still missing 1” 和 “Verified 0, still missing 2”。[英文冷重开截图](screens/en-wrong-ac-cold.jpg)

| Chromium 回执 | 结果 |
| --- | --- |
| [中文基线](baseline-zh/browser.xml) | 1/1 |
| [中文候选](candidate-zh/browser.xml) | 1/1 |
| [英文候选](candidate-en/browser.xml) | 1/1 |

本包有 test、launcher、回环网络限制和共享辅助模块。NAMED_EXPORT_SHARED 指向 fixture，NAMED_EXPORT_LOOPBACK 指向 fixture/loopback.c。NAMED_EXPORT_SOURCE 指向本机 1100-yebai-paid-b0d10906/live，NAMED_EXPORT_PRIOR_PNG 指向已归档真实 A/B/C 原生 1× PNG。fixture/run.sh 为中文，fixture/en/run.sh 为英文。参数依次为干净检出、新证据目录、baseline 或 candidate、完整 SHA。截图的钱包金额来自本机媒体桩。

[实付 A/B/C 原材料与账本](https://github.com/ganjmeng/ComfyArt/tree/eb835afd721996a2f850ac4048a110fc8da3dccd/qa/1100-yebai-paid-b0d10906/live) · [已归档实际 A、B 与错板 C 的 1× PNG](https://github.com/ganjmeng/ComfyArt/tree/e69e238b530d5eaabd954c91cd43eea0800238b8/qa/1252-yebai-reference-native-exports-8742e526/native-1x)
