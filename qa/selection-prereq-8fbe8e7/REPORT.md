# #1100 删除已选 B 后的自检计数

本机 Chromium 对照沿用 YEBAI LAB 简报、两轮答项、已批准的三张方向板，以及选择 B 后暂停、删除 B 再 Continue 的操作。两边均由真实应用的 HTTP、MCP、SQLite 与画布执行。模型和供应商使用本机替身，真实供应商调用及费用为零。

| Git 候选 | 预期生成 | 自检生成 | 仍在画布 | 缺失 | 实际替身提交 |
| --- | --- | --- | --- | --- | --- |
| `e3d7739` | 3 | 4 | 2 | 1 | 3 |
| `8fbe8e7` | 3 | 3 | 2 | 1 | 3 |

两次回放各有一次 Start，Continue 均沿用原 run。B 核验失败时无新增路由、询价、报价卡、上传、生成命令或供应商提交。画布保留 A、C。新候选的浏览器可见提示为「要 3 张图，已生成 3 张，画布上 2 张，缺 1 张」。 [新终态截图](8fbe-after/05-terminal-self-check.png) · [旧请求与自检](e3d-before/evidence.json) · [新请求与自检](8fbe-after/evidence.json)

自检追问后，固定模型脚本还会提议生成并发出一行完成文案。应用拒绝该生成请求，最终仍显示结果未通过自检。原始记录保留了脚本请求与执行回执。 [最终工具回执](8fbe-after/evidence.json)

这次补充验收固定在 `8fbe8e7a251e0337fbb165ef5e14750d580ad4b8`，源码树 `5a7592ea38edc2daf9cb9637f2ca90cbc9836497`，打包树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。当前 Draft 候选的七条验收仍保留在 `e3d7739` 的原证据包中。 [对照摘要](SUMMARY.json)

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/new-results
```

复跑使用构建产物和与该提交 `package-lock.json` 对应的 Node 依赖。Python 依赖来自额外目录时设置 `POSTER_EXTRA_PYTHONPATH`。脚本限制网络到本机环回，公开记录中已清除短时凭证并替换命令关联标识。 [校验清单](SHA256SUMS)
