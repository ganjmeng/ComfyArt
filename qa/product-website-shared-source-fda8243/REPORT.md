# SONA 产品官网来源验证 · #1103 / #1109

Chromium 使用 `fda8243fe16a2cc42fd709450df57c3f9030f7ad` 的已提交前端产物，148 个文件均与 Git blob 一致。模型和付费图像 API 均使用本机替身，六条回放无非回环请求，真实费用为零。问询沿用同一份 SONA brief 和 B/C/A 答项，初始均未选中。 [精确源码及产物](checkout-provenance.json) · [回放与固定 brief](replay/README.md) · [问询截图](cases/anchored/01-intake.png)

| Lovart 历史真实结果 | ComfyArt 本机 Chromium 回放 |
| --- | --- |
| 66 积分，1 张 2048×1536 产品原图和 3 张 2048×1152 分区原图。 [历史原图与积分](https://github.com/ganjmeng/ComfyArt/blob/b2fdad66daaf15b98129efbffe0c8768cb3d66b5/qa/product-website-94dcc27/lovart-originals.json) | 两次确认的替身报价分别为 9 和 32 积分。相同原图落画布后，3 张 2048×1152 分区占位图引用原图。 [锚点报价](cases/anchored/03-first-quote.png) · [分区报价](cases/anchored/04-section-quote.png) · [最终画布](cases/anchored/05-final-canvas.png) |

每条获批的分区编辑都可追溯到原图 3,923,424 字节，SHA-256 `5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2`。三个编辑分别上传并校验同一原始字节。分区画质、标题排版和真实计费仍待供应商实测。 [Lovart 原图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-01.png) · [原始图像下载修复](https://github.com/ganjmeng/ComfyArt/pull/1181)

| 场景 | Start HTTP 202 | 本机替身报价查询 / 图像提交 / 上传 | 截图和请求 |
| --- | ---: | ---: | --- |
| 锚点生成落图后提交分区 | 2 | 6 / 4 / 3 | [画布](cases/anchored/05-final-canvas.png) · [请求](cases/anchored/requests.json) |
| 直接使用画布上传图 | 1 | 4 / 3 / 3 | [画布](cases/uploaded/05-final-canvas.png) · [请求](cases/uploaded/requests.json) |
| 原始上传图随同一任务 Continue | 1 | 4 / 3 / 3 | [暂停](cases/uploaded-continue/02-paused-before-quote.png) · [分区报价](cases/uploaded-continue/03-first-quote.png) · [画布](cases/uploaded-continue/05-final-canvas.png) · [请求](cases/uploaded-continue/requests.json) |
| 缺来源 | 0 | 0 / 0 / 0 | [拦截](cases/early-missing-ref/05-quote-refused.png) · [请求](cases/early-missing-ref/requests.json) |
| 引用已上传但未被用户选中的图 | 0 | 0 / 0 / 0 | [拦截](cases/wrong-upload-ref/05-quote-refused.png) · [请求](cases/wrong-upload-ref/requests.json) |
| 把已落锚点当成风格参考 | 1 | 2 / 1 / 0，均来自原先批准的锚点 | [拦截](cases/wrong-anchor-mode/05-quote-refused.png) · [请求](cases/wrong-anchor-mode/requests.json) |

缺源时的界面提示指导用户上传主参考，或批准一张基准图并等待落图。未选图片和风格参考均在新增报价或收费提交前被拒绝。候选真实 Chromium 6/6 通过。 [场景结果](cases.tsv) · [缺源提示](cases/early-missing-ref/05-quote-refused.png)

| Continue 复现 `9d469e0` | Continue 修复后 `fda8243` |
| --- | --- |
| 原图 `loose:0` 和任务检查点已恢复，真实 Continue HTTP 200。随后三行报价报错，0 次价格查询、0 次图像提交。 [错误现场](cases/9d-continue-red/diagnostic.png) · [请求与检查点](cases/9d-continue-red/requests.json) | Continue 仍只发送语言及路由里的原任务 ID。原始 Send 的参考 ID、定位和摘要保存在检查点。恢复后显示三行报价，确认一次提交 3 张分区图。 [三行报价](cases/uploaded-continue/03-first-quote.png) · [请求与检查点](cases/uploaded-continue/requests.json) |

请求记录保留本机端点的模型、比例、引用方式、上传摘要和确认 HTTP 状态。通过按字段提取去除了完整对话、运行环境及模型端请求头。历史基线新增的缺源拦截可以对照之前会产生三条文生图请求的截图。 [旧候选缺源请求](https://github.com/ganjmeng/ComfyArt/blob/b2fdad66daaf15b98129efbffe0c8768cb3d66b5/qa/product-website-94dcc27/cases/early-missing-ref/requests.json)
