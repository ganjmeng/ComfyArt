# #1111 包装流程定向验证

正式 Draft 源码 `925248698648fbb7e11c644bebe6a6d8c81fe98f`，前端树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`。TypeScript 检查与 Vite 构建通过，148 个前端产物逐字节一致。原版门禁与同产物对照由 GitHub Actions 在仅回环网络运行。 [部署与门禁源码](hosted-pins.json) · [原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47665742310)

## 1,242 项定向检查全部通过

- 同一轮已放置锚点和上传原图进入报价、批准、三张续图的实际请求。第一张 3:4，后三张 4:3，旧版四张同卡批准继续有效。
- 引用错误、锚点未落图、排队时回执未知均在询价或发送前拦截。等待浏览器时收到取消保持原任务未知，排队请求零发送。
- 可核实退款、未被续图消费的锚点可恢复 3:4，保留原品引用。旧回执、已扣费回执及已关联续图记录按原任务处理。三张已批准续图按各自角色依次接收。
- 两条提交重试 HTTP 测试通过。全程运行本机供应商替身。

[pytest 日志](92524869-unit.log) · [逐项 JUnit](92524869-unit.xml) · [同提交浏览器、输入、请求与画布结果](../product-packaging-native-9252486/REPORT.md) · [当前自检的独立问题](https://github.com/ganjmeng/ComfyArt/issues/1182)
