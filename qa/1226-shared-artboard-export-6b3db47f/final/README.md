# #1226 · 同一生产构建的最终候选复验

在 `6b3db47ff0a870a55292fae1988fb5769a168e6c` 上独立重新运行真实 Composer、公开 `place_image` 与 `export_artboard`、画板工具栏 PNG 1×、两次保存重开。候选源码树 `5e35fb3707121e1bbcfde160a0fd6388f611eaf7`，生产 dist 树 `c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da`，与上一候选相同。随机画布 ID 和本机计时之外，验收回执与上一候选一致，重开后的画布截图逐字节一致。

MCP 和真实工具栏在重开前后的四份 220×205 PNG 全部匹配冻结 SHA-256 `39d024c1a7458b5dcfe0674dc0bd0e402d73dcfefbdca6787ea1ab7de3f08877`。原图 SHA、裁片坐标、同源资产与导出元数据均通过保留检查。供应商报价、上传、提交和新增费用均为零。

[最终候选回执](receipt.json) · [最终候选 Chromium](chromium.xml) · [相同构建的配对截图、PNG 和回放](../README.md)

另按归档中的 `bash ./fixture/replay.sh` 运行一轮。仍从两条公开路径在重开前后获得四份与冻结基线相同的 PNG。[评审包复跑回执](packaged-replay-receipt.json)
