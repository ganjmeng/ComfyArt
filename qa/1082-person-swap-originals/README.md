# #16 电商三图换人原件归档

两边使用同一套三张参考图和同一首轮指令。图一锁定插袋站姿、混凝土墙与斜向阳光，图二提供目标五官、卷发与金丝圆框眼镜，图三提供米白亚麻外套、白 T 和浅卡其百褶阔腿裤。简报要求一张纯视觉电商大片。左侧冻结为 Lovart 项目 `2xnl939be1vk` 的直出单图，右侧是 ComfyArt 从广场进入、自动挂技能后的同范围付费单图。 [锁定指令和角色](https://github.com/ganjmeng/ComfyArt/issues/1080) · [归档清单](../../911/person-swap/lovart/manifest.json)

| 姿态与光影 | 目标模特参考 | 实拍服装 |
| --- | --- | --- |
| ![斜光下的站姿和双手插袋](../../911/person-swap/ref1-pose-scene.png) | ![圆框眼镜和微卷发](../../911/person-swap/ref2-target-face.png) | ![米白西装和卡其百褶长裤](../../911/person-swap/ref3-real-outfit.png) |

| Lovart 实付原件 · 1536×2048 | ComfyArt 实付原件 · 1792×2400 |
| --- | --- |
| ![Lovart 保留插袋站姿和斜光，换成米白穿搭](../../911/person-swap/lovart/stage1-raw-1.png) | ![ComfyArt 略偏正面，保留暖灰墙面、斜光和米白穿搭](../pr1082-d52cf104/originals/ws_21ab8ba8e81c_0.png) |

本轮直接查看原件。两张保留同类混凝土墙面、斜向光带、双手插袋、及肩微卷发、圆框眼镜、浅色套装和黑鞋，画面中未见文字或水印。左侧人物略侧身、头向旁倾，右侧人物更正面、头部更直，落脚位置和裤褶也有差异。右侧报价和生成请求是 3:4、1536×2048，保存的 PNG 为 1792×2400，接近 3:4。两边成片分别保留实际像素和各自哈希。本轮查看只补原件归档，历史视觉和流程 PASS 仍归原签收。 [历史左右对照](../pr1082-d52cf104/06-lr-compare.png) · [设计原件终签](https://github.com/ganjmeng/ComfyArt/pull/1082#issuecomment-7385445536) · [产品视觉及流程终签](https://github.com/ganjmeng/ComfyArt/pull/1082#issuecomment-7385468097)

Lovart 一次出图，实耗 21 积分。ComfyArt 的正式对话存有同一文案和三张参考的顺序，生成参数沿用相同三个 shape，以 `content` 传入，角色分工由指令表达。该路径零问询，回答一张 6 积分报价，生成数量 1。等待回执记录成片落板，并指向本归档的原件文件名。参考原件 SHA 已与冻结清单和 GitHub blob 对照，历史运行未另存上传字节 SHA 或浏览器独立下载 SHA。回执采集时已交付首图，助手快照仍为 `streaming`，并弹了未获批准的 12 积分补两图报价。没有新增供应商任务或费用。 [首图报价](../pr1082-d52cf104/04-turn1-quote.png) · [落板与未批准后续报价](../pr1082-d52cf104/05-canvas-result.png) · [规范化回执](receipt.json)

WaveSpeed 正式广场任务扣 US$0.059400，另两笔误走无技能直链的自由对话诊断合计 US$0.118800，全部三笔共 US$0.178200。两笔诊断只纳入历史总账，正式右侧只使用任务 `21ab8ba8e81c476f894af6bb16f35961` 的一张原图。按当时批准的 US$0.35 上限，产品、设计与 QA 把该原件顺延到最终提交 `893b9322`。EL 在同提交的门禁退出 0，PR squash 为 `3f1a7f91`。本轮只整理已付费原件和记录，新增费用为零。 [任务账本](../pr1082-d52cf104/audit/generation_runs.json) · [用量记录](../pr1082-d52cf104/audit/usage.json) · [EL 四源核账](https://github.com/ganjmeng/ComfyArt/pull/1082#issuecomment-7379732979) · [最终门禁](https://github.com/ganjmeng/ComfyArt/pull/1082#issuecomment-7386447376)
