# #22 原版门禁证据与比例回退夹具修复

原候选 `29950838` 的精确托管门禁复现主干 17 项已知失败，另有一项 4:5 回退用例等待报价超时。同产物对照 `4e4a0132` 消除历史 17 项，保留同一新增超时，单测 6,585 通过、26 跳过，E2E 214/215。两份 ZIP SHA-256、CRC 和失败身份已核对。 [精确原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47814708754) · [同产物原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47814709145) · [精确制品回执](exact-47814708754.json) · [同产物回执](same-dist-47814709145.json)

两份源码本机复现时，常规显式 4:5 请求均通过。失败用例人为关闭比例覆盖来走 1:1 精确尺寸默认路径，模拟供应商目录遗漏了已有的 Qwen Edit schema。只补齐该用例的冷目录数据，原有断言、生产代码和 `18f2e379` 构建产物一致。精确和同产物各通过全模块 20/20（含常规 4:5、回退与拒绝用例），无真实供应商事务。 [补丁](fix/rollback-schema-fixture.patch) · [精确回测](fix/exact-ratio-module.xml) · [同产物回测](fix/integration-ratio-module.xml)

新精确 `2a6133c5` 和同产物 `f599747d` 的托管原版门禁已重新启动。此次改动只验证比例回归。默认生成影像与发布签收仍待验。 [新精确门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47819011309) · [新同产物门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47819011078)
