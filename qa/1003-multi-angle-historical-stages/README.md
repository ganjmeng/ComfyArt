# #1 耳机多角度三段历史实付证据

冻结简报是「商品详情页，纯白无缝背景」。同一张耳机正面 PNG 为 700×700，SHA-256 为 f92f6c3e…。Lovart 选来源 B「只上传 1 张正面主图」、画幅 A「1:1 方图」，随后按请求再次提交同一 PNG，再选格 1 正面、2 四分之三、3 侧面。Lovart 线稿原件为 1152×2048，三张成图各为 2048×2048。历史余额下降 17 + 57 = 74 积分。ComfyArt 三段脚本沿用简报、原图和等价选择；没有启动默认模型规划器。 [Lovart 冻结输入、实答及原件](https://github.com/ganjmeng/ComfyArt/tree/44b6ab3756a96f82ec85e31525a31c07728d690d/911/lovart-ai/20261116-multi-angle)

| 历史阶段 | 可验证资产 | 已有判定 |
| --- | --- | --- |
| 0f0e9328，US$0.2763 | 一张 1440×2560 预览、三张 2048²，四张均是全尺寸供应商 PNG | **HOLD**。预览像着色渲染，第 7 格重复正面而非俯视，第 2 张成品反转自己选中的格，耳杯、连接与材质有差异。 [四张原件](https://github.com/ganjmeng/ComfyArt/tree/73918e6f1e60390c7e7e10a78887c9ed12c2bca8/911/wavespeed/20261117-0f0e9328-scripted-failure/downloads) |
| 5cf1a349，US$0.1035 | 一张 1440×2560 原生供应商线稿，SHA-256 bbfb2c13… | **产品阶段通过**。编号九格、白底黑线与第 7 格俯视通过。原 QA 报告记录第 2 格与计划朝向不同；产品裁定成品应锁定用户实际看见并选择的格。2/6/9 相似仍保留。 [原图与 QA](https://github.com/ganjmeng/ComfyArt/tree/ffc403b0d47530f2d42f6bfd845c7e9890bca8ae/911/wavespeed/20261117-5cf1a349-preview-hold) · [产品裁定](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-6951304159) |
| 660c4026，US$0.1728 | 格 1/2/3 的三张 1024² 评审板右槽抽图，逐像素核对评审板。回执记载三张完整 2048² 的 SHA，原始文件目前未找到 | **历史产品限定成品通过，原 QA HOLD 保留**。三张保持站内已选预览的各自朝向；格 2 与 Lovart 选中的另一侧构图不同。QA 还记录格 1/2 白底和边距、格 2 偏暗、格 3 头梁短桩。 [原 QA/账务记录](https://github.com/ganjmeng/ComfyArt/tree/118f63d9d23ca7afeaffa4b9e8d736a43e1bf104/911/wavespeed/20261118-660c4026-finals) · [历史产品裁定](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-6954371860) · [左右对照与抽图来历](https://github.com/ganjmeng/ComfyArt/tree/0bc1d395f2f6a7e3e9b88534835f5bde5f148a3a/911/wavespeed/20261120-660c4026-lovart-ours-lr) |

![同案 Lovart 真实线稿、右侧早期实付失败和后续实付线稿](preview-compare.jpg)

![三行分别为正面、四分之三和侧面，三列分别为 Lovart 原件、右侧首轮失败原件和后续评审板抽图](finals-compare.jpg)

上图只供缩览。历史 660c4026 抽图与其归档评审板的同一块 1024² 像素逐一核对，完整供应商 PNG 的摘要另列。抽图不能替代 2048² 成品原件的同字节回放。三笔金额为各历史档案自己的报价及共享钱包对账口径，本次支出为零。

正式合入的 1fe5844c 签收范围仍为中文默认链至首张未确认报价。主干后续 Chromium 已使用同一份 5cf1a349 真线稿落板，并验证三枚历史裁切 SHA；替身负责最后三张。此次补齐历史证据索引，未重新执行技术回归、未新增正式效果签收。 [历史签字](https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-7073103752) · [主干真实线稿回放与请求](https://github.com/ganjmeng/ComfyArt/blob/e60bace1d98b3b44596eca9816aa862d45a9fbd3/qa/offline1002-main-browser-9db9275/full-wire.json)

## 机器核查与重建

[机器回执](receipt.json) 为每个阶段记录候选、历史任务范围、判定、原资产固定公链、SHA、字节和尺寸。后续成品每档记录独立的抽图 SHA、原评审板裁切框、原件缺失和历史账目所记摘要。[冻结清单附加片段](evidence-fragment.json) 提供既有校验器可用的 files 与 receipts 增量；合入时按路径去重，保留现有首报价回执。此包只有缩览和文本，没有复制既有大图。

```bash
python3 -B build_evidence.py /path/to/checked-out-review-assets /path/to/this-package
```

## 历史供应商原件只读恢复

三个历史任务从 WaveSpeed 查询均返回 HTTP 200、状态 completed 及一条结果链接。随后按结果链接执行不带帐号凭据的 GET，三个 CDN 均返回 HTTP 403 AccessDenied，未恢复可做原件字节校验的 2048² PNG。全程未新建任务或扣费。 [脱敏读取回执](provider-read.json)
