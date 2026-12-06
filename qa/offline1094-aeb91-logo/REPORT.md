# #1093 极简几何 Logo · #1094 比例回归

候选 `aeb91a6678623fcecfd8976daae32b6205482a8b`，整树 `250e63c4d3efa25b0598ca2855afe4900bd4cf4e`，前端打包树 `18f2e3790ab501a9063e87b897fddda5fb7b6a28`。在同一构建上重新运行 Chromium。技能入口、上传、问询、费用确认、HTTP MCP 和画布均走产品逻辑。上游 LLM 工具调用及供应商由本机替身提供，实际费用为零。

| 轨迹 | 所见结果 | 证据 |
| --- | --- | --- |
| 固定原图与原始 brief | 无问询。唯一报价与 Start，确认前零生成，确认后一次图片编辑。1:1，落图及下载原件 2048×2048。 | [原图与报价](source/02-source-before-start.png) · [终态画布](source/03-final-canvas.png) · [请求与回执](source/evidence.json) |
| 同 brief 缺图 | 一张零预选问询。零报价请求、零报价卡、零生成，画布空白。 | [问询与画布](missing/02-missing-source-canvas.png) · [请求与回执](missing/evidence.json) |
| 用户明确追加 4:5 | 模型替身仍在报价和生成调用中提出 1:1。产品报价与实际提交都使用 4:5，确认后只提交一次。MCP、浏览器请求及下载原件均为 1638×2048，无追加问询。 | [用户输入与报价](ratio/02-source-before-start.png) · [终态画布](ratio/03-final-canvas.png) · [请求与回执](ratio/evidence.json) |

两个上传用例均核对了浏览器实际上传的源 shape、内容引用、供应商替身收到的原件以及画布原件的 SHA-256。源文件哈希为 `8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1`。用户追加比例后的下载原件另有独立哈希，证据中记录了两侧的实际文件。 [固定源图](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/originals/turn2-01-after-state.png)

冻结 Lovart 对照以同源照片和原 brief 生成一张 2048×2048 Logo。当前 ComfyArt 原始 brief 流程同样落一个 2048×2048 产物，另需显式费用确认。右侧画布中的生成结果为标记 MOCK 的替身图；正式几何提炼、负空间、色彩与文字控制、模型的自主分流及真实费用仍待实测。4:5 为额外用户约束用例。 [Lovart 画布](https://github.com/ganjmeng/ComfyArt/blob/b1216744c54e213d80b9fd7e252c20f56f7a12da/911/logo-abstract/lovart/04-turn1-result.png) · [Lovart 原件](https://github.com/ganjmeng/ComfyArt/blob/b1216744c54e213d80b9fd7e252c20f56f7a12da/911/logo-abstract/lovart/originals/turn1-01.png)

重放脚本验证候选树、打包树和原图 SHA，在清洁环境限制到本机回环网络。需要仓库的 Python 测试环境、Playwright、Chromium 和 C 编译器。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/turn2-01-after-state.png /path/to/new-results
```

[机器摘要](SUMMARY.json) · [原图 JUnit](source/browser.xml) · [缺源 JUnit](missing/browser.xml) · [明示比例 JUnit](ratio/browser.xml) · [校验清单](SHA256SUMS)

## 共享配置回归与托管门禁

最小修复通过 `USER_RATIOS` 共享表恢复单图的用户明确比例覆盖。技能继续采用现有的 Agent 规划和确认卡。前端打包树与独立复建一致。1030 条定向测试和原 #994 全文件 20 条 Chromium 复跑通过。隔离撤回共享登记时，同一供应商请求断言识别到错误的 1:1 提交。 [定向 JUnit](related-tests/ratio-unit.xml) · [完整比例浏览器 JUnit](related-tests/ratio-sweep.xml) · [初次失败对照](related-tests/ratio-red.xml) · [固定用例](../regression-cases/runs/aeb91a6-1093.json) · [原版门禁矩阵](https://github.com/ganjmeng/ComfyArt/actions/runs/47609738912)
