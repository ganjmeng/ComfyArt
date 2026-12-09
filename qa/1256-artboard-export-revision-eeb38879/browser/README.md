# #1226 · 长画布的原生导出版本复验

最终 eeb3887955d1370b2a067c03f43f5b38f7113c69、tree 5337dc4ef6b6a72abfe73065805bd2d7d178c17a、dist d97f6dc535852a6912faa0757e69d7127f85ca72。原生 Chromium 1/1，28.10 秒。复用野白同批实付源、真实 Composer 和合成器，脚本规划及连接限制在本机回环。

普通画布读取覆盖 57 个图层，返回 20,580 字符。实际运行中的六次定向读取均为 572 字符，只返回 A、B 的 ID、尺寸和内容版本。参考 C 和另外 48 个检测文字层未进入定向结果。[实际定向读取](compact-verification.json)

| 操作 | 终态 |
| --- | --- |
| 导出 A 后修改 A，再导出 B | 暂停，只核实 B，A 过期，提示重新导出已修改的画板 |
| 编辑后同轮重导 A | 正常完成，两张核实 |
| 只改参考画板 C | 正常完成，A/B PNG 逐字节等于既有原件 |

同轮重导的 A 与独立读取当前画板的 2560 × 1440 PNG 逐字节一致，沿用已有 88b7f7a1… 文件。测试宿主模拟 ComfyUI 同名异内容自动追加 (1) 的约定，两次改 A 用例都重新读取旧 URL 核验原始旧字节仍在。原图层与资产记录完整保留。供应商费用及媒体操作均为 0。[终态与 URL 回执](receipt.json) · [新版 A 真 PNG](https://github.com/ganjmeng/ComfyArt/blob/4710ca9271b7270b1fc9d7bb9e4e54542a890ef7/qa/1256-artboard-export-freshness-4c944162/native-1x/A-current.png) · [原件清单](native-png-manifest.json) · [JUnit](browser.xml)

![长画布，旧 A 不再计入当前交付](screens/stale-a-terminal.jpg)

[重导完成截图](screens/refreshed-a-terminal.jpg) · [只改参考 C 截图](screens/outside-edit-c-terminal.jpg)

复跑使用仓库测试依赖、系统 Chromium、Playwright 和 C 编译器。NAMED_EXPORT_SHARED 指向 fixture，NAMED_EXPORT_LOOPBACK 指向 fixture/loopback.c，NAMED_EXPORT_SOURCE 指向归档实付 live 目录，NAMED_EXPORT_PRIOR_PNG 指向原始 A/B/C 目录。fixture/run.sh 的参数为精确检出、新证据目录、candidate 和完整提交。把上方链接的新版 A PNG 下载到拟输出目录的上级，使用 `candidate-01/refreshed-A-1x.png` 作为相对路径。回放会和它做逐字节对照。
