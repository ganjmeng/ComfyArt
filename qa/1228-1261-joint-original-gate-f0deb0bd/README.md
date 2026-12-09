# #1228 与 #1261 的联合原版 Gate

[正式离线运行 48295347680](https://github.com/ganjmeng/ComfyArt/actions/runs/48295347680) 的候选是 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679`，源码树 `d5e3ace85cdf2da84a95cdda01882d93d053fec1`，发行构建树 `654de56285c3c2e002c545ac6ef3687eec26a50c`。工作流包装提交只新增 Gate YAML，测试运行在固定候选树。

类型检查及生产构建通过。Python 单测 7,028 通过、26 跳过，Chromium E2E 220 通过，Node 470 通过。原始归档大小 50,660 字节，SHA-256 `513def2dda0ce2f8f96b32800f7f09f5f9237d2fced584d1e45955d9ee910e98`，25 个 ZIP 条目 CRC 均通过。 [分组对账](gate.receipt.json) · [复跑版本](pins.json)

[真实 Chromium 双画板联合回放](https://github.com/ganjmeng/ComfyArt/tree/ed02edff9ddae57ebf61295f6ae15cbea4aeac1a/qa/1228-1261-joint-native-f0deb0bd) 单独记录原生正确与错误批次、被改画板的过期导出、按尺寸重导和冷重开。
