# 星穹剑姬 #32 透明立绘首锚

冻结用户简报和 Lovart 作答 A / ABC / A 保持一致。首阶段交付规则为 1366×2048 透明 PNG。竖版开屏与横版 Banner 继续待办。原先回环模型提示 1,034 字符，超过官方 Qwen 文生图接口的 800 字符上限。新回放使用 230 字符、675 UTF-8 字节的等义中文模型提示，并保持报价和提交输入一致。 [冻结场景](fixture/CASE.json)

## 供应商能力

- WaveSpeed 的官方 Qwen Image 2.0 文生图文档和 12 月 8 日官方 API 目录都给出 `prompt`、`size` 和 `seed`，并支持 `1366*2048` 的提交表达。目录没有透明输出参数，历史 #1094 Qwen Edit 原件也是 RGB PNG。正式文生图任务还未执行，实际像素和原生 alpha 未核实。 [官方 Qwen 文档](https://wavespeed.ai/docs/docs-api/wavespeed-ai/qwen-image-2.0/text-to-image) · [只读目录摘要](current-provider-schema.json)
- WaveSpeed 的共享去背景接口接受一张原图并明确承诺带 alpha 的 PNG。目录列价 Qwen US$0.03、去背景 US$0.004。价格是目录值，供应商报价、真实出图、账务及切边质量待实测。 [官方去背景文档](https://wavespeed.ai/docs/docs-api/wavespeed-ai/image-background-remover)
- Lovart 的 1344×2016 立绘原件实测为 RGBA。Alpha 范围 0–254，1,004,486 像素完全透明，四角完全透明。审图还需检查完整剑身与双足、肢体间隙、尖细发丝、白金装甲和保留轮廓。 [左侧原件](https://raw.githubusercontent.com/ganjmeng/ComfyArt/7f4d6a897846ec62f4e9ca5d675b8b8a728b3477/911/lovart-ai/game-art/originals/turn2-01.png) · [像素证据](lovart-anchor-alpha.json)

![Lovart 原件在棋盘上的预览与真实 alpha 通道](lovart-anchor-matte-and-alpha.jpg)

## 共享报价与原图回放

| 候选 | 分支 | 结果 |
| --- | --- | --- |
| `b65e1cdf` | 原始精确报价取消 | 原生取消零作业、零上传。 |
| `b65e1cdf` | 不透明负例 | 1366×2048 RGB PNG 同 SHA 落板，原生产出记录显示已落板，媒体资格检查拒绝该文件。 |
| `b65e1cdf` | 透明合成正对照 | 1366×2048 RGBA PNG 有透明背景与实心主体，媒体资格检查通过。 |
| `b65e1cdf` | 第二张去背景报价红例 | 共用报价路由返回空，卡显示未定价，未发去背景询价或提交。 |
| `3052e0ff` | 单一清单项负例 | 分卡报价通过。同一计划项的第一笔已用完，付费准入阻止第二次任务。 |
| `3052e0ff` | 独立去背景项确认 | 正常显示第二张报价卡。首次底图 PNG 作为唯一路由输入，上传 SHA 与画布原件一致。仅一笔替身去背景，被交付的合成文件为 1366×2048 RGBA。派生项目待办。 |
| `3052e0ff` | 独立去背景项取消 | 原始 RGB 底图保留。去背景上传、提交均为零。没有后续媒体步骤。 |

`3052e0ff` 以 `b65e1cdf` 为父提交，源码树 `22a786272a5881266c463ec7078d90ac6f89176b`，dist 树 `67b4201d3b6ab1fc72daf591f1621183fb3db052`。共享 `remove_background` 报价及浏览器继承同一 WaveSpeed 配置解析器。显式模型如不属于该功能，或缺少来源，审批和浏览器提交之前返回失败。前端生产产物不需重建。主干可直接应用，该版本为 `f6bb5d05`，其 dist 使用主干现有版本，136 项定向测试通过。 [主干回归](standalone-main-targeted.xml)

6 条原生浏览器验证通过，包括独立捕获的原版未定价取消。共享定向测试共 293 通过、4 跳过。回环响应的 RGB 和 RGBA 都是带标记几何测试图，验证文件资格与流程。真实 ComfyArt 星穹剑姬原件、去背景边缘、人物一致性及对照审图尚待。测试期间没有供应商媒体调用或扣款。 [原生回放](native-replay-01/browser.xml) · [去背景回放](native-cutout-04/browser.xml) · [定向测试](shared-cutout-targeted-final.xml)

![修复前，去背景卡显示未定价](screenshots/01-original-unpriced-cutout.png)

![修复后，独立去背景卡显示所用模型及价格](screenshots/02-fixed-priced-cutout.png)

[原版取消回执](native-cutout-red-publish-01/auto-exact-cutout-cancel-cutout/receipt.json)
· [修复后原生 Start](native-cutout-04/auto-exact-cutout-start/receipt.json)
· [修复后原生 Cancel](native-cutout-04/auto-exact-cutout-cancel-cutout/receipt.json)

## 复跑

使用对应精确提交和干净的工作树。把证据目录置于仓库检出之外。使用安装了仓库测试依赖、Playwright 和 Pillow 的 Linux Python 环境，并准备 Chromium 以及 C 编译器。本目录内的回环守卫限制外网。可用 `GAME_TEST_PYTHON` 指向测试环境，`GAME_CHROMIUM` 指向 Chromium 程序。每次运行都要求新的证据目录。

```bash
bash fixture/run.sh /path/to/combined-b65e1cdf /tmp/fresh-anchor
bash fixture/cutout-red/run-cutout.sh /path/to/combined-b65e1cdf /tmp/fresh-unpriced-cancel
bash fixture/cutout-patched/run-cutout.sh /path/to/combined-3052e0ff /tmp/fresh-cutout
python fixture/inspect_anchor.py /path/to/future-supplier-original.png
```

透明资格检查要求 PNG、精确像素、四角透明及足量真实透明区和实心主体。输出来料不通过时记录并暂停视觉签收。执行去背景前应核对真实底图构图，若底图已经满足透明检查，无需这一笔。使用同一已验输入做专业审图和派生，保留生成源图、去背景稿和可独立重复的 alpha 指标。
