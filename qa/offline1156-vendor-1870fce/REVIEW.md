# #1156 ACP Kit 与错误诊断复验

候选提交 `1870fce4de000f7556ed009973be016792d5efa4`，直接父为 `9e15902782113422fd41429b9a419ce42660e721`，原候选为 `01b3ac9a32fce81960ee2acc5c82dd275164f91d`。

Kit 完整性检查在原候选检出 `bot/_acp_provider.py` 被改写。现在从 `9db9275` 恢复原字节，维持现有锁定哈希。Hermes 通过已有扩展点把每轮 MCP 请求头随本机或 SSH 启动配置传递，DeepSeek Harness 复用相同的应用层 HTTP MCP 配置函数。续轮和切换模型测试覆盖请求头随当前启动更新。 [原 Kit 检查](baseline-vendor.log) · [Kit 与打包树检查](dist-and-vendor.log)

两个提供方的本机测试替身各覆盖返回诊断和抛出链式异常。旧流程在四例均保留了合成标记。候选在转发诊断、写聊天通知和运行状态之前擦除当前轮的标记。共享异常日志同步擦除链式异常中的标记，保留原错误类型和上下文。 [合成诊断对照](diagnostic-before.log) · [候选测试](candidate-tests.log)

本机 Chromium 用同一冷目录编辑场景再次验证报价与实际模型一致。Start 后执行一次模拟上传和一次模拟生成，合成结果放回画布。真实供应商请求和费用均为零。 [Chromium 测试日志](browser.log) · [模拟请求](synthetic-edit-route.json)

![本机 Chromium 合成编辑结果](synthetic-edit-canvas.png)
