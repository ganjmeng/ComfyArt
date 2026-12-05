# #990 换装参考图顺序验证

只读审计发现 Full App 混合上传换装测试会检查画布绑定顺序、参考图数量和产物，但没有校验实际模型请求中两张参考图的位置。用本机 Chromium 只调换发往 mock WaveSpeed 的两个 URL，原测试仍通过。两张图仍是原始文件且都成功上传，实际模型请求却把衣物放在人物之前。[旧测试日志](baseline.log) · [旧测试实际请求](baseline-swapped-clothing.json)

在 `260b298ebb8dd4d6321b041a7ba77d62aa784e29`，测试按模型请求里的 URL 查回 mock 实际接收的原图字节，分别与人物和衣物样图匹配，再检查人物排在第一位。正负例使用同一个模型、同一尺寸和提示词，各发送一次请求并在画布交付一张图。归一化本机端口后，请求体仅有参考图顺序的差异。换装组 4 项通过，另在确切提交重跑混合输入的正负例 2 项通过。[换装组日志](targeted.log) · [确切提交日志](chromium.log) · [正常顺序](person-first-provider-wire.json) · [调换顺序](reversed-wire-refs-provider-wire.json)

截图为实际 Chromium 渲染的提问卡，仅用于说明操作界面；参考图顺序由实际 HTTP 请求和原图 SHA-256 证明。[Chromium 提问卡](person-first-question-card.png)
