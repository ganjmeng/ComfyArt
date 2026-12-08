# PULSE #34 的 Usage 与已付静态任务核查

PULSE 的原生运行只发出一次浏览器生成请求、一次供应商静态任务，视频请求为零。隔离库同时留下代理 generate_image 和供应商 text_to_image 两条 US$0.09 记录。当前 Usage 端点会返回这两行，界面分别显示一次扣费。页面的 total 用于分页，显示的余额取自 WaveSpeed。现有证据未出现第二个供应商任务。

供应商任务 d3b7b85b57da476e964a81628301e70e 已通过只读恢复确认完成，原件为 1440×2560 PNG，SHA-256 为 3d8f99e4ec97b7b7305e8693b5daace965ef1e95adc67c4c303921ef9ae7391a。原生红例的 25 秒上限发生在下一张动效提问卡的选择器。更早的失败是脚本从模型上下文查找等待回执时得到 None。归档保留静态原件和原始红例。原生补验使用同一真实字节或原任务只读结果，须核对等待回执、画布落点与动效阶梯。[原生红例](https://github.com/ganjmeng/ComfyArt/blob/30a400ba185b1fccf96752288df9085e2b16c2bf/qa/1126-pulse09-real-static-3bd24bff/live-native-red.xml) · [只读恢复](https://github.com/ganjmeng/ComfyArt/blob/30a400ba185b1fccf96752288df9085e2b16c2bf/qa/1126-pulse09-real-static-3bd24bff/supplier-result.json)

## 共享计量投影

已审阅 #1174 链路以 dd74f84f 的 AgentUsageLink 保存明确关联，cf06f94a 将命令身份传过浏览器任务边界，e7f39279 从已持久化的内置 MCP 准入建立关联。38a1c661、8b99a001 和 0e1b490f 补齐浏览器回执丢失与供应商接收状态不确定的处理。默认展示经关联的供应商报价，同时保留原始遥测行。若已关联的代理事件计费状态未知，页面保留未知状态。未关联的历史行继续可读。#1184 的 da2116d3、d263e83a、abaf51b3 分别覆盖活跃 HTTP turn、断点续接身份和 Stop 交接。合入时需要保持这些保护。[已归档原生 Usage 对照](../../1138-admission-usage-comparison/REPORT.md)

相同的六个本地 Usage 投影用例在 3bd24bff 得到三通过、三失败，在已有共享候选 0e1b490f 六通过。已验证同作用域匹配、金额相同的历史孤立行、不同工作区隔离、未知计费、供应商零金额以及两笔同价独立任务。附加的既有 SQLite 测试确认图像转视频准入仅关联正确类型的供应商事件。测试没有外部请求。[3bd 红例](projection-3bd.xml) · [0e1 绿例](projection-0e1.xml) · [真实 SQLite 关联测试](existing-store-link-0e1.xml)

选取现有链路的应用层补丁预检，涉及 22 个路径，13 个文件在 3bd 上无法直接应用。冲突覆盖内置 MCP、浏览器提交流程、计量和失联回执保护。#1126 源码与门禁保持在原发布路径。旧的 3bd 遥测只有不同形态的历史标识，按金额或时间合并会误删独立扣费。后续共享集成使用经验证的准入到供应商事件关联。[补丁预检](direct-apply.log) · [本地投影测试](test_usage_projection_contract.py)
