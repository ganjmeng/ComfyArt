# #990 请求保真验证

两个用例均使用本机模拟服务。请求记录来自实际 HTTP 接收端，图像来自该次测试的实际上传或应用界面。

## 视频分镜

提交 `12c379bb11e9175e06890edb1ac7d52c73720c2e`，以 `46210839` 为直接父提交。旧测试只检查两段后续请求的参考图字段非空，第三段复用第一段尾帧时仍通过。修复后的测试给第一、第二段短片各设不同的首尾色，按第三段 POST 中的 URL 查找实际上传的 PNG 字节。正确参考为蓝色尾帧，错误参考为红色。正负例拼接视频的 SHA-256 相同，旧尺寸与产出断言看不出差异。

- [旧测试实际请求](storyboard-baseline-wire.json)
- [正例请求](storyboard-approved-wire.json) · [正确的第三段参考帧](storyboard-approved-scene-3-frame.png)
- [负例请求](storyboard-wrong-reference-wire.json) · [实际误发的参考帧](storyboard-wrong-scene-3-frame.png)

保留真实本机 HTTP、生产页面逻辑的 Node 测试运行器和 PyAV/FFmpeg。分镜提供原始上传帧 PNG。完整 `test_storyboard_flow.py` 与 `test_wavespeed.py` 共 87 项通过。

## 包装四图

提交 `4037eff3a5c6228a5832c6358c4e37e865ebb8c0`，直接父提交为分镜修复 `12c379b`。旧测试丢弃实际 POST 路径上的模型 ID，再用报价模型填充实际结果，导致只将第三张改发真实登记的本机 Flare Edit 路由也能通过。修复后的测试按提示词匹配报价和 POST，并从 mock HTTP 路由取实际模型。

正例与负例的报价都显示四条 Sunburst Edit 和模拟总价 29 积分。两个用例均落地四张图，尺寸和 PNG SHA-256 逐张相同。负例唯一业务字段差异是第三张实际提交到 Flare Edit，报价与实际请求的比较只拒绝这一行。

- [旧测试实际请求](packaging-baseline-wire.json)
- [正例报价、实际请求和 PNG 哈希](packaging-approved-wire.json)
- [换路由负例的实际请求和 PNG 哈希](packaging-wrong-model-wire.json)
- [真实 Chromium 负例的待批准报价卡](packaging-quote-card.png)

实际 Chromium 的中文和英文正例、英文模型路径负例均通过。
