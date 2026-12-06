# #31 的同前端来源与景别继续验证

`934db3a5` 通过 512 项定向测试，1 项跳过。Continue 从同一授权运行恢复冻结来源和来源要求，覆盖后续消息选择了另一技能的情形。 [日志](verified-resume.log) · [JUnit](verified-resume.xml)

`b956ca6b` 将用户确认的景别存进已有运行检查点。Continue 在同一授权域恢复；同一次报价重复同一景别时，在计价前拒绝。此前的五个原生 Chromium 用例在这次精确提交复跑皆通过，源码、源码树和 148 个前端文件已核对。 [精确提交与树](pins.json) · [浏览器结果](result.txt) · [原始用例及复跑程序](https://github.com/ganjmeng/ComfyArt/tree/15a64de9bc4fa02f3fd9cf6a16dbd8a3dc963253/qa/portrait-studio-admission-0c41062)

![确认只做半身后，特写请求被拒](half-only/02-admission-stopped.png)

这些回放提供流程证据。明示文字景别、专门重做和续项、正式提交及真实人像视觉与账务仍待验。

`cbc09225` 再将结构化计划限定到当前助手消息。592 项定向通过，原生 Chromium 五例再次全部通过，仍使用同一前端树。 [景别恢复范围及复跑命令](cbc09225/SCOPE-REPORT.md) · [592 项 JUnit](cbc09225/scope-final-cbc09225.xml) · [5 项原生结果](cbc09225/result.txt)
