# 雾栖淘宝首图的固定验收

主干同步候选 `d806fdbc59dc7f77942591a600a6471ab2849cf9` 的第一父是原 Draft `2d6eaba884a4afa6c94a8fcb6f68ec19e406edb4`，第二父是主干 `9db927553255a86a232e4efd698da977db7cac9e`。原生产改动保留。Vite 独立构建的 148 个文件逐字节一致。定向 1299 项通过；2 项失败与该确切主干断言逐字匹配，涉及 locale 使用量记录与旧的外部同帧重试期望，仍由已有的主干门禁跟进。 [主干全门禁汇总](https://github.com/ganjmeng/ComfyArt/issues/870#issuecomment-7445559811)

之后的独立提交 `d98f10c0e048f7ee17833ebfdccff72ab182a441` 在收口说明中把尺寸守卫跳过的模型写成短名。共享选模诊断中的原始 ID 保留。真实 `canvas.quote_route` 的离线诊断前后相同，用户可见 note 在中文和英文都使用短名。专项 506 项通过。两次 Chromium 运行的是该提交。dist 树 `a79837f97bd94487a14e86078a8b657502aa991e` 与纯合并完全相同。 [note 修复前](note-before.json) · [note 修复后](note-after.json)

| 固定运行 | 实际浏览器与本机供应商替身 |
| --- | --- |
| 官方纯文 A/A，单张首图 | 两道零预选问题。锚点和首图分别确认。首图引用已落图锚点，两次提交产生两张 `2048×2048` 资产，正常收口。 |
| 单独的 A/A/B，明确要求先比较三套方向 | 锚点一次提交，三个方向板引用同一锚点，共四次提交。浏览器呈现三张已加载预览，停在零预选方向卡，自填可用。 |

![零预选的首图问询](intake-questions.png)
![先确认一个独立锚点](anchor-quote.png)
![锚点出现后单独确认首图](separate-hero-quote.png)
![明确选择三套方向时的未预选停止点](unselected-directions.png)

两条离线路径复用历史真实产品锚点，后续输出标注为本机替身。模型收口文案来自脚本和真实共享 note，验证的是字段与渲染。真实供应商调用次数与费用均为零。既有付费成片以原归档为准。 [Lovart 实图](https://github.com/ganjmeng/ComfyArt/tree/4e5782bc9edb56b0c69320dbe189d224a0434a9f/911/taobao-product/lovart) · [ComfyArt 历史实图](https://github.com/ganjmeng/ComfyArt/tree/3146bbd1ad3872f76df2060a342de2f310c96549/qa/pr1090-dbc4f731)

![真实 Chromium 的画布和模型短名收口；画面右边标注为替身](hero-canvas.png)

补拍仍使用同一提交。两张图均已完成浏览器解码并进入视口，截图内的替身图像素与本机夹具颜色一致。 [逐例机器记录](scenario-summary.json)
