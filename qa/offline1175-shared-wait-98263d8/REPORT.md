# #1002 浏览器刷新验收

最终提交 `98263d8c7e90331a8406712ddd0739f5dd443c39`，前端源码树 `d601757650486d757423a127b5495b05c89fa07d`，后端源码树 `ae14e2dfb8010f16d617ab297990bf210483b4bf`，构建树 `e3e0ae9dff7fa26af64abae8c65fb7a7408fe1ed`。逐字节核对了 148 个构建文件与 Git 对象。真实 Chromium 156 使用本机项目、WebSocket 和 MCP 路由，规划模型与供应商使用夹具。真实供应商调用和费用均为零。 [构建出处](checkout-provenance.json) · [构建文件 SHA-256](tracked-dist-sha256.txt)

首张成片处理中，旧页面 JavaScript 和 WebSocket 实际接收原等待指令。物理刷新后，新页面以 `wait_reattach: true` 携原等待凭据注册，从新连接收到新的等待 ID，并等待同一张持有卡和原供应商任务 `ws:task2`。任务仍处理中时，旧 ID 的迟到回执返回 HTTP 200 和 `ok: false`，旧连接身份向新 ID 提交回执返回 HTTP 403。 [刷新前](in-flight/06-before-physical-reload.png) · [刷新后](in-flight/07-after-physical-reload.png) · [授权、回执和请求](wire-manifest.json)

同一 Agent 回合沿用原来两张报价卡的确认。夹具仅收到四次提交，无额外确认、手动继续或重复任务。画布和台账均有一张 1440×2560 线稿预览与三张 2048×2048 独立模拟成片。成片各携相同的 700×700 原图和不同裁格。裁格尺寸依次为 469×822、440×822、457×822。 [完成画布](in-flight/09-preview-and-three-mock-finals.png)

Chromium 用例 1 项通过，用时 15.99 秒。11 项后端定向测试通过，覆盖旧页面回执兼容、原始等待期限、持有卡身份、停止与换回合。 [浏览器日志](browser.log) · [浏览器 JUnit](browser.xml) · [后端日志](backend.log) · [后端 JUnit](backend.xml)
