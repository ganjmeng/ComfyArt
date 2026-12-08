# #1178 独立技术复核

同一冻结目录和 planner 文本通过产品实际的 `canvas.quote_route` 和 `generate_image` MCP handler。探针在浏览器转接边界截获实际出参，模拟该边界的回应并阻断所有 socket 连接。文件中的报价模型、分流原因、像素参数和浏览器转接载荷均来自实际路径。供应商请求为 0。

| 控制项 | 主干 9db92755 | 候选 a4051345 |
|---|---|---|
| 冻结 KuroBrew 摄影，未锁画幅 | 两路 Recraft V3 / Logo | 两路 Flare / 通用生成 |
| 冻结摄影，2048 × 1366 与 3:2 | 两路 Flare，比例守卫跳过 Recraft | 两路直接选 Flare，报价层级 2k |
| 独立字标，白底 | 两路 Recraft V3 / Logo | 两路 Recraft V3 / Logo |
| 独立字标，白底下加聚光灯或边线 | 两路 Recraft V3 / Logo | 两路 Flare / 通用生成 |
| 非摄影短语描述真实搪瓷徽章上的字标 | 两路 Recraft V3 / Logo | 两路 Flare / 通用生成 |
| 冻结摄影的承载物前插入软换行 | 两路 Recraft V3 / Logo | 两路 Recraft V3 / Logo |
| 明确手选 Recraft V3 | 两路 Recraft V3 / 用户指定 | 两路 Recraft V3 / 用户指定 |

候选引入的两项白底误分流提示完整记录在 `candidate.json`。长方式短语通过字标与承载物关系判断时，承载物取六词窗口的末词。背景后的照明和边线因此被当成了实体载体。真正的复合名词 `background tile` 和直接雕刻在产品上的字标需要保留为对照。

两版另有相同的 `model: "auto"` 兼容边界。独立字标的报价和转接元数据均是 Recraft，但浏览器转接的模型参数是字面值 `auto`，前端走默认选项的风险来自 `src/botCommands.ts:168`。这一控制没有执行浏览器模型选取或供应商调用。
