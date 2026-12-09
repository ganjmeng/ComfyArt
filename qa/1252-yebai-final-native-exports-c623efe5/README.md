# #1226 · 最终原生导出复验

精确提交 c623efe5259d14b3224b5fe42a200aea316cf9fb、tree b4815363c195c604b1d40d5087d270e99d2629db、dist 7351364bed6c46eb7be4e45ab30eed365c72a7c1。沿用 8742 版的同一野白实付批次、完整 UUID 和用户原句。Chromium 1/1，19.81 秒。

- 保留参考画板 C，请求 A+B。实际导出 A+B 时完成，核实 2 张。实际导出 A+C 时暂停，只核实 A，仍缺 1 张。两个场景都保留 C 的画板与子图层几何和属性。
- 从真实合成器取回 A、B、C 的 2560 × 1440 1× PNG。逐字节比对 8742 版的三个已归档文件全部相同。沿用已有原件，未再存副本。
- 使用本次真实 A+B 工具回执离线验证英文「Export two artboards based on reference artboard C as PNG.」，核实 2 张且清单只有 A/B，无新增模型请求。
- 回环脚本只控制模型工具调用，实际导出、PNG 和终态走正常应用。媒体操作和供应商费用均为 0。

[中文终态与 PNG 哈希](exact-01/receipt.json) · [英文回执](exact-01/english-reference-receipt.json) · [JUnit](exact-01/browser.xml)

![参考 C，A+B 正例完成](exact-01/correct-ab-terminal.jpg)

![参考 C，A+C 错板暂停并显示尚缺 1 张](exact-01/wrong-ac-terminal.jpg)

错板截图中的脚本先前回复仍可见，终态卡明确记录了未过自检及暂停。三个 PNG 的原生文件和完整摘要继续保留在归档。 [原生 A、B 及反例 C](https://github.com/ganjmeng/ComfyArt/tree/e69e238b530d5eaabd954c91cd43eea0800238b8/qa/1252-yebai-reference-native-exports-8742e526/native-1x)

## 复跑

用 `NAMED_EXPORT_SOURCE` 指定实付三张 PNG 的本机目录，用 `NAMED_EXPORT_PRIOR_PNG` 指定上方原生文件目录。设置 `NAMED_EXPORT_SHARED` 为本证据目录，`NAMED_EXPORT_LOOPBACK` 为同目录的 `loopback.c`。`NAMED_EXPORT_PYTHON` 可指向装了仓库测试依赖的 Python。用 `bash run.sh <ComfyArt检出> <新输出目录> candidate c623efe5259d14b3224b5fe42a200aea316cf9fb` 启动。 [实付原件与账本](https://github.com/ganjmeng/ComfyArt/tree/eb835afd721996a2f850ac4048a110fc8da3dccd/qa/1100-yebai-paid-b0d10906/live)
