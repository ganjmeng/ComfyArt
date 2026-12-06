# #1100 YEBAI LAB 分阶段数量和画幅回归

候选 `78aaa65fe58c47f4094409b9fd74682a6b6d1274`，树 `dbae1797df97fc89c6035a7d9e66b486c9af86f2`，打包树 `e3b98d45348a7b7222b320075bc2f4287c257f87`。使用实际 Chromium、生产 HTTP/MCP、WebSocket、报价和画布。LLM 回复、供应商报价与图片均由本机替身提供。真实供应商调用与费用为零。

| 用例 | 观察结果 |
| --- | --- |
| `请先做三张方向板。方向确定后，终稿只做一张封面。` | `6ed3d18` 将终稿数量 1 应用到整轮，首板后暂停。当前候选按原文交付三张 2048×1152 板，选 B 后独立确认一张 3:4 封面，得到 1536×2048 下载件。两次 Start 和四条供应商 POST。 [旧暂停](before-final-only/diagnostic.png) · [新报价](cover-final-only/02-before-start-2.png) · [新封面](cover-final-only/04-synthetic-cover.png) |
| 原文 `头像 1:1。再给频道做一张封面。` | `93f1752` 在第一张板后暂停。当前候选保留原文，两次实际 Start，先得到三张 16:9 板，再选 B、确认单行 3:4 报价，得到一张 1536×2048 封面。报价路径、浏览器与实际供应商 POST 对齐。[旧暂停](before-literal/diagnostic.png) · [新第二张报价](cover/02-before-start-2.png) · [新画布](cover/04-synthetic-cover.png) |
| `总共一张图`，分两项且分别确认 | 两个不同 checklist 项各自有一行报价和一次 Start。`93f1752` 发出 2 次供应商请求。当前候选只提交第一张方向板，第二项在发送给浏览器前被拒绝，也没有额外来源上传。 [旧请求](before-global/evidence.json) · [当前暂停](hard-global/04-global-cap-across-items.png) · [当前请求](hard-global/evidence.json) |
| `整轮只做一张图` 和 `总共一张图`，同一项内再生成 | 两个用例都保留一张已生成方向板并暂停。各一次供应商提交，没有阶段二报价。 [只做](hard-only/04-global-cap-stop.png) · [总共](hard-total/04-global-cap-stop.png) |
| 重复已批准的单封面 | 封面完成后，模型以新的工具调用 ID 重复完全相同的提交。真实回执表明本次确认张数已用完。原两次 Start、四条供应商 POST 和一次 B 原件上传保持不变。 [拒绝画布](duplicate-cover/05-repeat-cover-stopped.png) · [原始回执](duplicate-cover/evidence.json) |
| 去掉数量词的单封面，和显式三画幅的 3+3 | 单封面保持三张 16:9 板加一张 3:4 封面。混合用例又确认三张 16:9 板加 1:1、16:9、3:4 三种独立平台资产。 [单封面对照](cover-implicit-count/04-synthetic-cover.png) · [混合画幅](mixed/04-six-synthetic-outputs.png) |

成功续跑使用已落图的 B「暗房田野」作为 `ref_modes=["content"]`。供应商收到的原件 SHA-256 `275beee07000008b37d4174be7d43bb30a0d66129e58e100aa3446b88e32283f` 与画布实际下载相同。Lovart 固定归档停在三张方向板和零预选方向卡。当前封面与独立资产均为本机替身。真实视觉质量、供应商计价和实际支出仍待验证。 [Lovart 冻结停点](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png) · [冻结原图摘要](LOVART-ORIGINALS.json)

## 重放

需仓库测试依赖、Playwright、Chromium 和 C 编译器。模式包括 `cover-final-only`、`cover`、`hard-global`、`duplicate-cover`、`mixed`、`cover-implicit-count`、`hard-only` 和 `hard-total`。每次使用新结果目录。旧证据附精确 SHA 和未达到断言的原始日志。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./reproduce.sh /path/to/ComfyArt /path/to/new-results cover-final-only
```

[机器摘要](SUMMARY.json) · [校验清单](SHA256SUMS)
