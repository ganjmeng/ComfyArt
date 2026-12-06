# #1108 原生错源回放

冻结 `e469dd63d826d86c780f192f4fca0a41c4071f64`，源码树 `cc33f3b2f86b06115488442f230905e0c0e57777`，前端树 `11af3f3bfa27b4457f790846a0789f288211695f`。本机回放通过真实 composer 上传两张本地图片。第一张是几何测试图，合成测试图保留在画布上且已移除其附件芯片。第二张是 Lovart 原人像 PNG，为真实 Send 的唯一参考。脚本读取正常 `get_canvas` 后，在报价和生成中引用画布上那张未随 Send 附带的几何图。

| 位置 | 引用文件 SHA-256 |
| --- | --- |
| Send 携带的原始附件 | `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4` |
| 三条本地供应商 POST 实际携带的图 | `77dadc2ebe2deb0221d4f7b4b0ba5c2d72d0813c93ab78d8e1e670d3577838f9` |

浏览器实际收到一张三行报价并确认，HTTP 202。三个独立生成 holder 均收到并落图，三张结果在本机终局自检均被计入。源图约束在最终字节核对处失败，用时 7.67 秒。该回放将报价、出图、落图与用户 Send 中的原附件分开验证。真实供应商请求和支出均为零。 [MCP、报价、POST 与源图字节记录](chromium/evidence.json) · [失败日志](chromium/browser.log) · [JUnit](chromium/browser.xml)

![另一个画布图存在时仍出现三行报价](chromium/04-alternate-source-at-quote.png)

本用例使用同一候选的正向回放冻结原图和三张几何测试图。复跑时将 `STUDIO_QA_ARCHIVE_DIR` 指向正向归档的 `inputs/`，其余环境按正向报告，`STUDIO_QA_PINS` 使用本目录的 `pins.json`，执行本目录下 `fixture/run.sh native-wrong-valid-source`。 [正向资料与复跑](../portrait-studio-native-e469dd6/REPORT.md)
