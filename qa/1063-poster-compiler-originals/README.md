# #8 回声山谷音乐节海报冻结归档

> 为「回声山谷独立音乐节 ECHO VALLEY 2026」设计一张主视觉海报：主题「在群山与晚风里听见现场」，时间 2026年10月16日–18日，地点 杭州良渚大屋顶草坪，面向20–35岁热爱独立乐队与户外露营的年轻人。

两边使用 #1062 的音乐节简报，先交付四维方向板，再独立确认一张 2:3 主海报。Lovart 首轮选 C/A/D，依次为通用竖版 2000×3000、原样保留日期和只保留主题、时间、地点。第二轮选 A/C/C/B。ComfyArt 签收记录确认首轮零预选、零出图、零扣费，实际交付 2:3。`09-stage2-result-canvas.png` 的完成文案给出右侧实际方向为 01-1 居中堆叠、02-1 山谷舞台、03 琥珀×松绿、04-1 高瘦衬线。正式答题事件的选项 ID 未公开，左右方向板各自的选项语义见下图。 [冻结简报与 Lovart 选项](https://github.com/ganjmeng/ComfyArt/issues/1062) · [右侧首轮问询](../pr1063-705d606e/02-turn1-card.png) · [右侧四维选卡](../pr1063-705d606e/06-followup-card.png) · [右侧完成画布与收尾](../pr1063-705d606e/09-stage2-result-canvas.png)

| Lovart 四维方向板，2048×1152 | ComfyArt 四维方向板，2560×1440 |
| --- | --- |
| ![Lovart 四区方向板](../../911/poster-compiler/lovart/stage1-raw-1.png) | ![ComfyArt 四行方向板](../pr1063-705d606e/raw-1-direction-board-openai-gpt-image-2.6-flare.png) |

Lovart 将四维做成等面积网格，单独展示三种线框，暖山谷、月夜和黑白红日插画的差异也一目了然。色彩行把每组色板带进完整缩略图，字体区直接试排中英文海报标题。ComfyArt 的奶油纸白横条更统一，三款布局缩览和三种黄昏画面保有可辨识差异，字体行直接比较紧窄衬线、粗无衬线与手写字标。右侧色彩行是一组四个命名色块，终稿配色与板一致。若要比较多套色板的应用，左侧已有三套完整缩略应用可作视觉基线。 [右侧方向板设计签收](https://github.com/ganjmeng/ComfyArt/pull/1063#issuecomment-7350105387)

| Lovart 最终海报，2000×3000 | ComfyArt 最终海报，1568×2352 |
| --- | --- |
| ![Lovart 深蓝山谷插画音乐节海报](../../911/poster-compiler/lovart/stage2-raw-1.png) | ![ComfyArt 暖黄山谷摄影感音乐节海报](../pr1063-705d606e/raw-2-final-poster-openai-gpt-image-2.6-flare-edit.png) |

Lovart 以满版深蓝山谷插画为主，红日和向外扩散的同心弧线呼应“回声”，巨幅中文节名与右侧竖排英文字建立醒目的音乐节识别。ComfyArt 以高瘦深绿英文衬线标题和奶油白留边建立上下秩序，中段的斜阳、暖灯舞台与前景观众构成较写实的现场。右图的主题、日期和地点集中在底部，两条细线稳住版面，小号日期地点在缩图上更弱。两图均以山谷舞台对应简报，已签收的右侧终稿保留标题、主题、日期和地点，未添加阵容、票价或赞助商。现有 2:3 原件可用于回测；印刷色彩、成品尺寸和小字可读距离需要单独样张确认。 [设计核图](https://github.com/ganjmeng/ComfyArt/pull/1063#issuecomment-7350105387) · [历史产品签收](https://github.com/ganjmeng/ComfyArt/pull/1063#issuecomment-7350142685)

Lovart 两段各消耗 15 积分，余额 1526 → 1511 → 1496。交付后可选延展卡未提交。ComfyArt 的方向板任务 `b16bd8153f714bceb377c3775c1174d3` 花费 US$0.09，主海报任务 `3e6bd6c7a4e147b8a27ecbfd4dce73d3` 花费 US$0.1035。原始参考附件请求未公开，QA 和设计确认终稿编辑显式引用 Stage 1 方向板。右侧主交付后以文字提出延展建议，历史画布还显示了后续标签页关闭造成的等待错误。工程核对第三笔任务 `6291df65b880403b8f8cf27a41d2ff3a` 为另计 US$0.1045 的误重发，钱包实际净扣 US$0.298。产品评论另提 1360×2048，签收用精确尺寸以 QA、设计与原件一致的 1568×2352 为准，公开归档没有足够证据将另一尺寸绑定到第三笔任务。账本原始导出和独立落板下载哈希未公开。 [工程核账](https://github.com/ganjmeng/ComfyArt/pull/1063#issuecomment-7350167521) · [规范化回执](receipt.json)

付费运行绑定 `705d606e`。最终门禁在仅改测试的 `05c690e9` 通过，合入 `55ab1eb6`，未重新出图。四张原件使用 `b7db25b` 已有媒体，自动检查原件 SHA-256、像素尺寸和历史回执字段。本轮为历史视觉回测，当前主干原生重放与新生成结果仍待各自验证。 [QA 最终门禁](https://github.com/ganjmeng/ComfyArt/pull/1063#issuecomment-7351499372) · [合入提交](https://github.com/ganjmeng/ComfyArt/commit/55ab1eb6ec2eae7891fee19079893b545aab249b)
