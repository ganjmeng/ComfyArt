# #1147 合入和 #1156 主干集成

## #1147

最终候选 `8f15bd694ffc052a9e72148a0bb63f6cdff169db` 的中英文打包锁定分别断言 `settings.usageUnknownCost`。合并前的两个候选在浅克隆都复现了哈希失败，主干 `84de8f33d891022a4211e735701bfba7602c631c` 的同一对用例通过。对新增键的文案变更会触发单键断言，既有键的文案变更仍会触发原有哈希断言。

深度 1 的最终候选通过完整打包测试 75 项。GitHub Actions 通过后，#1147 squash 合入 `9db927553255a86a232e4efd698da977db7cac9e`。[Actions 打包门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47559230062/job/145796367749)

## #1156

实际候选 `aebfbef3daba3acc7940bb30bce00179ad0e634d` 对主干 `9db927553255a86a232e4efd698da977db7cac9e` 的差异，经独立快速复核具有与上版同一 stable patch ID，保留共享审批和新主干的 #1150 路由更改。复跑通过 317 项，包含 ACP 子进程和本机 HTTP、SQLite、恢复及迟到回执、包装和 #1150 的两个回归文件。

候选仍为 Draft。独立离线探针在 `premium-website` 重现冷目录时的模型漂移。报价卡显示 Recraft V3，用户 Start 后，首次询价已加载目录，提交前改选同价 Flare，当前额度允许发送。修复需要在报价前准备相关目录、持久化批准模型，并在实际发送前校验。

[打包日志](full-pins.log) · [317 项输出](main-aebfbef.log)
