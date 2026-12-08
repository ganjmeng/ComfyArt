# #911 共享规划的明确像素与比例

候选 `5bca380d54f6031918787c1394f4b75626c59f09`，父提交 `3052e0ffbc329681c15fad0eb6991dc562bdc406`，源码树 `9ecf2d354b4f8dd2bcfdc7f7906fa4a54b9b7d47`，前端树 `67b4201d3b6ab1fc72daf591f1621183fb3db052`。

共享 agent_plan 现在能保留用户和单个工具调用明确给出、并与所选比例一致的像素。规划提示要求传递明确宽高。批准步骤与执行复用校验标记，确保第二次参数归一化保留相同宽高。原有固定尺寸、模板、专用精确模型和多图确认计数规则保持各自原路径。单独写比例时仍使用配置表。

## 零费用红绿回放

| 候选 | 物料与动作 | 原生观察 |
| --- | --- | --- |
| `3052e0ff` | 开屏 Cancel | 同一简报含 1080×1920 和 9:16。实际报价请求使用 1152×2048 单参考。取消后上传及提交均为零。 |
| `5bca380d` | 开屏 Start / Cancel | Qwen Edit 单参考 1080×1920。Start 上传一份相同 SHA 的原件，提交一次并落板精确 1080×1920 回环图。Cancel 上传及提交均为零。 |
| `5bca380d` | 横幅 Start / Cancel | Qwen Edit 单参考 2048×1152。Start 上传相同透明原件一次，提交一次并落板精确 2048×1152 回环图。Cancel 上传及提交均为零。 |

每条 Chromium 回放先读取回环模型目录，使用 #32 已验收实付 RGBA PNG 作为唯一参考。其 SHA-256 为 `ca4c9b549346d008b7841673eb3c1f6a2088f5ae680b82877b34e1b2d73a7066`。画布上传、下载和保留原件通过逐字节校验，两条 Start 的供应商替身接收了同一原件。金标响应使用标明合成的几何回环图。外部供应商费用为零。

- [修复前的 1152×2048 报价回执](baseline-01/0-cancel/receipt.json)
- [开屏精确报价](native-01/0-start/01-one-exact-quote.png) · [开屏 Start 回执](native-01/0-start/receipt.json) · [开屏 Cancel](native-01/0-cancel/receipt.json)
- [横幅精确报价](native-01/1-start/01-one-exact-quote.png) · [横幅 Start 回执](native-01/1-start/receipt.json) · [横幅 Cancel](native-01/1-cancel/receipt.json)
- [1,037 项定向回归](routing-targeted.xml) · [4 项修复后 Chromium](native-01/browser.xml) · [1 项修复前 Chromium](baseline-01/browser.xml)

## 复跑

使用各自干净的检出、Linux Chromium、项目 Python 测试环境和真实透明参考原件。证据目录放在源码检出之外。脚本包含回环网络守卫，付款环境变量不会传入。

```bash
GAME_STAGE_TWO_ALPHA=/path/to/accepted-transparent.png \
  bash fixture/run.sh /path/to/5bca380d /tmp/stage2-native
GAME_STAGE_TWO_ALPHA=/path/to/accepted-transparent.png \
  bash fixture/baseline/run.sh /path/to/3052e0ff /tmp/stage2-old-native
```

尚待真实目录及报价验证、供应商原件、角色一致性、可编辑文字和审图。之前冷目录未就绪时错选模型的问题独立记录。
