# #39 换装与项目参考栏的组合回放

本地 QA 组合 `de09b49dafaff00c1d17d5fca9807cf1d2751f15`，tree `a6248e69ffb5b7f490f3419bffbe9cdec48b4407`，dist `d990663c4b35267d7eaf0273e339ce01e2e5411e`。父提交为 #1119 `bc05342afd1ae6244f939069e6e6034c3d0dd5ac` 和 #1196 `5c85bbb9d6dd6eb23ae21efac69ed712351bf614`。源码自动合并，只重建存在冲突的生成产物。Node 24.22.3、Vite 8.3.4、与锁文件匹配的依赖下，TypeScript、构建和一项 Chromium 回放均通过。组合已保存至 QA 分支，两个公开 PR 仍各自为 Draft。

| 阶段 | 浏览器与机器观察 |
| --- | --- |
| 准备 | 通过真实换装技能入口，先上传原人物图，再上传原服装图。参考栏出现两个当轮选中且边界不相交的缩略图，Composer 显示 `image-1`、`image-2`，画布图形为 0。 |
| 送入与确认 | `/send` 顺序为人物 `loose:0`、服装 `loose:1`。一张可编辑的零预选问询卡，按历史选 A。一行报价，原生 Start 一次返回 202；确认前供应商素材上传、生成提交和画布图形均为 0。 |
| 提交 | Sunburst Edit 一次回环生成，3:4、2K。供应商收到人物、服装两张原图字节，顺序与角色一致，提示词 SHA 与历史一致。 |
| 交付 | 画布仅有一张 1664×2224 的 PNG。下载 SHA `3e585cf288da2b79b23a4941af1d13d29e53b5fb9a2f90001eaeace988db5f23` 与历史实付原片逐字节一致。 |

这次使用原有原图、脚本规划和本机供应商回环，无外部调用、生成费用或新图质量结论。截图中的 $10.00 账户余额和 11 积分为本机夹具显示。 [回执](receipt.json) · [JUnit](browser.xml) · [历史实付原片](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/911/ours/clothing-swap/main-88cbd358)

![准备阶段两张原图显示在项目参考栏，画布为空](00-composer.png)

![确认后画布只显示换装成品](03-canvas.png)

项目参考栏按最近添加排序，因此服装卡可能先于人物卡出现。Composer 与请求仍按人物、服装排列。卡片当前只标示选中状态，后续可用当前草稿序号表达顺序。 [原生问询](01-intake.png) · [原生报价](02-quote.png)

[QA 组合源码](https://github.com/ganjmeng/ComfyArt/tree/de09b49dafaff00c1d17d5fca9807cf1d2751f15)
