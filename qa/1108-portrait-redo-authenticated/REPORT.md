# #31 双语单图重做浏览器回归

源码 `b8ca76802cf46f1ff9d4cbabffe5d641f5f939f4`，只修改测试 `tests/test_skill_e2e_portrait_studio_redo.py`。真实 Chromium 通过 composer 文件上传，将原图摘要绑定到活跃项目里的真实附件。脚本替换模型回答，共享 Local 代理、有效租约、MCP 和画布命令路径均实际执行。供应商在本机，外部请求、扣费均为零。

中文和英文首次生成均完成。一次原生三行确认，三个测试供应商请求和三个景别落板，均使用经浏览器上传的同一原图字节。三段回复按顺序各出现一次。原测试中单独重做半身及保留现有三张原图的断言仍在。

首次对照中，用户在原画布直接输入重做，下一条 Send 自动附带了第三个刚落板的景别。测试没有脚本化选中该产物。只清除自动选中以后，原历史消息的图片芯片仍然在相同页面可见。将定位器限制到 composer，就能验证新 Send 的参考列表为空。

空参考的纯文本重做仍返回 `status=source_changed`、`kind=approved_source_changed`、`submitted=false`、`charged=false`。这是同一真实路径上的独立服务端缺口。Legacy `portrait_studio_redo` 直接调用 `generate_image` handler，当前聊天仍属于受保护的人像工作流，调用缺少批准的原图凭据。测试在实际回执处报红，并保留输出没有被提交的证据。

下一步应沿用共享的已上传源证明和 Local 单行报价流程。按当前会话、项目、所有者与有效租约恢复与复验首次真实 Send 中原图的 ID、路径、摘要，保留既有计划的半身 slot 和相邻画布落位，在确认后用标准单次 image admission 执行。可复用 `freeze_input_image_source`、`_verify_chosen_image`、`verify_image_placement`、`issue_image_admission`；相关验证已存于 `test_uploaded_image_source.py`、`test_single_image_source.py` 与 `test_approved_image_placement.py`。

[双语回执](REDO-RECEIPT.json) · [回放日志](exact.log) · [JUnit](exact.xml)
