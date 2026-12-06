# #1099 YEBAI LAB 单封面画幅回归 · #1100

候选 `93f1752eba0ffb91e49ab22fdbc535d03add2746`，树 `0c3b7d69216f3c7d0a918742877bfd2c6e2d12f5`，打包树 `e3b98d45348a7b7222b320075bc2f4287c257f87`。三个轨迹均在 Chromium 操作，经过生产 HTTP/MCP、下发 WebSocket、确认与画布。LLM、供应商计价和图片均使用本机替身，真实供应商调用与费用为零。

| 轨迹 | 冻结 brief 后追加的原文 | 结果 |
| --- | --- | --- |
| 明确一张封面 | `头像 1:1。再给频道做一张封面。` | **失败。** 三行报价保留 16:9。实际 Start 后只提交首张 16:9 板，付费守卫记录当前方向板项 `used 1 of 1`，运行暂停，保留一张图。阶段二未询价或提交。[三行报价](cover/02-before-start-1.png) · [暂停画布](cover/diagnostic.png) · [原始回执](cover/evidence.json) |
| 去掉数量词的对照 | `头像 1:1。再给频道做封面。` | **通过。** 保持三张 16:9 板，选择 B 后单独确认一行 3:4，交付一张 1536×2048 合成封面。[第二张报价](cover-implicit-count/02-before-start-2.png) · [实际画布](cover-implicit-count/04-synthetic-cover.png) · [原始回执](cover-implicit-count/evidence.json) |
| 明确混合画幅 | `头像 1:1，横幅 16:9，封面 3:4。` | **通过。** 两次 Start，首轮三张 2048×1152，阶段二依次为 2048×2048、2048×1152、1536×2048。六张合成输出均实际下载。[报价](mixed/02-before-start-2.png) · [画布](mixed/04-six-synthetic-outputs.png) · [原始回执](mixed/evidence.json) |

字面用例的报价路由已经使用 `16:9`，其共享数量解析把「一张封面」记为整个目标 `requested_count=1`。首项生成消费上限后，第二个生成命令在到达浏览器与供应商之前被拒绝。无数量词对照继续使用同样的 `头像 1:1`，`requested_count=0`，从而单独验证 3:4 封面。严格的含数量原文由第一行单独保留。 [暂停日志](cover/browser.log)

成功轨迹逐行核对报价路由几何、WebSocket 命令、浏览器提交的尺寸、供应商估价/提交实际模型与档位、下载文件的尺寸和哈希。第二阶段每个编辑请求使用已落图的 B「暗房田野」shape，MCP 指定 `ref_modes=["content"]`。B 原件上传 SHA-256 `275beee07000008b37d4174be7d43bb30a0d66129e58e100aa3446b88e32283f` 与画布下载一致。固定 Lovart 归档停在三板和未选择的方向卡，B 的继续路径由本机模拟。真实出图效果和成本仍待验证。 [Lovart 冻结停点](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png) · [Lovart 实图摘要](LOVART-ORIGINALS.json)

## 重放

安装仓库测试依赖、Playwright、Chromium 与 C 编译器，使用新结果目录。`cover` 记录当前精确失败并退出 1。`cover-implicit-count` 和 `mixed` 记录各自通过的控制轨迹。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./reproduce.sh /path/to/ComfyArt /path/to/new-results cover
```

[机器摘要](SUMMARY.json) · [校验清单](SHA256SUMS)
