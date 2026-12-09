# #1226 · 中文显式命名的双画板导出

用同一份野白电台实付批次 1100-yebai-paid-b0d10906 的 A、B、C 原件，在同一页面各恢复一个 2560 × 1440 原生画板。上排为原件，下排为具名画板。两版均在实际 Composer 提交同一句中文指令，指定完整 UUID 的 A 和 B，并要求 2560 × 1440、1× PNG。回环脚本只控制模型调用的目标，剪裁、合成、返回 PNG 和终态均走真实应用。[实付场景](https://github.com/ganjmeng/ComfyArt/issues/1100)

| 实际原生导出 | e5e048f5 基线 | 5f26c02 最终候选 |
| --- | --- | --- |
| A + B | 完成，2 张核实 | 完成，2 张核实 |
| A + C | 错误显示完成，2 张核实 | 自检未通过并暂停，只核实 A，仍缺 B |

三个 PNG 均出自真实合成器，跨版本各自摘要一致，RGB 与各自实付原件逐像素相同。模型回复为确定性本地脚本，供应商账务为 0，媒体报价、上传、提交为 0。两版 Chromium 各 1/1，两种选择分别保留实际终态证据。最终错板截图仍显示脚本模型先前的交付表述，终态卡另行明确标记暂停、核实 1 张、仍缺 1 张。[逐一摘要与终态](comparison-receipt.json)

旧版误判完成

![e5e048f5 上 A+C 与要求一致的错误完成状态](screens/baseline-wrong-ac.jpg)

新版正确完成 A+B

![5f26c02 正常完成 A+B](screens/candidate-correct-ab.jpg)

新版拒绝同尺寸错板 A+C

![5f26c02 的 A+C 画板身份核对失败及暂停](screens/candidate-wrong-ac.jpg)

## 复跑

用实际仓库测试依赖、系统 Chromium、Playwright 和 C 编译器。NAMED_EXPORT_SOURCE 指向实付源目录，包含 board-01.png、board-02.png、board-03.png。辅助模块已附，环境变量 NAMED_EXPORT_SHARED 和 NAMED_EXPORT_LOOPBACK 分别指向 fixture 目录和 fixture/loopback.c。运行 fixture/run.sh 时依次传入检出目录、新证据目录、baseline 或 candidate、对应完整提交。脚本为每次运行隔离临时目录和用户数据，并通过系统套接字限制及浏览器拦截禁止外网。基线在共享候选检出上以 Git 原始对象加载基线 self_check.py，验证其他产品文件与 dist 相同。候选使用干净检出。PNG 在现场逐张校验后随临时目录回收，证据保留各摘要和截图。
