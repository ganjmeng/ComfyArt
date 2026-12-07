# #32 星穹剑姬角色立绘与上线视觉原件

> 为一款二次元幻想 RPG 手游的新限定角色「星穹剑姬」做一组版本上线主视觉与宣传资产。

Lovart 项目 `2xqo0fwlojy8` 从纯文开始，未上传现成角色图。首轮零费用、初始零预选。实际选择星辉圣殿·白金紫，交付全身透明立绘、9:16 开屏与 16:9 横版 Banner，文字只保留「星穹剑姬」和「全新限定 即将上线」。原始作答中选择了三个不同物料，归档记录先完成风格说明和立绘锚点，再用该立绘作两次参考生成，原始服务端参考请求没有单独留档。 [冻结简报与验收条件](https://github.com/ganjmeng/ComfyArt/issues/1121) · [实际作答](../../911/lovart-ai/game-art/05b-turn2-answers-before-submit.png) · [原始操作记录](../../911/lovart-ai/game-art/notes.txt)

| 全身立绘锚点，1344×2016 | 竖版开屏，1080×1920 | 横版 Banner，2048×1152 |
| --- | --- | --- |
| ![星穹剑姬透明全身锚点](../../911/lovart-ai/game-art/originals/turn2-01.png) | ![星穹剑姬竖版开屏，角色将剑抬高](../../911/lovart-ai/game-art/originals/turn2-03.png) | ![星穹剑姬横版横幅，角色在右、标题在左](../../911/lovart-ai/game-art/originals/turn2-02.png) |

三张均保留银紫长发、白金甲片、紫色裙摆和紫芒长剑，人物体态会随用途变化。立绘以平稳站姿和向下持剑给建模、抠图或角色对照留出轮廓，PNG 保留透明通道。开屏把角色置于中央圣殿光束中，抬剑形成向左上的引导线，顶部优先展示角色名；剑尖和光效在边缘较近，缩小后副标会先失去辨识度。横幅把人物移到画面右侧，横向剑光把注意力带向左侧标题，留出较明确的文案分区。三张均展示角色物料，游戏界面及可玩性尚未进入此验收范围。 [历史三图落板](../../911/lovart-ai/game-art/05-turn2-canvas-overview.png)

扣费按实际生成顺序为立绘 15、开屏 17、横幅 17 积分，余额 1034 → 1019 → 1002 → 985，共 49 积分。文件顺序按画布登记，`turn2-02` 是横幅，`turn2-03` 是开屏。结束后只提出可继续做方图、三视图和图标等备选项，未开始下一笔生成。 [原始扣费与文件映射](../../911/lovart-ai/game-art/notes.txt)

ComfyArt #1122 仍为 Draft，记录时精确提交 `e2b1b9e0` 的 provider-settings CI 已绿，完整零费门禁有两条 UNIT 失败，E2E 已通过。`d1cb8a2e` 的早期零费门禁与产品、设计静态签字另有单独记录。当前归档已核验左侧原件；右侧还没有同简报已留档的画布回放、真实三张交付原图、实际供应商账单或效果签收。 [当前 Draft](https://github.com/ganjmeng/ComfyArt/pull/1122) · [精确提交门禁](https://github.com/ganjmeng/ComfyArt/pull/1122#issuecomment-7407628357) · [前一静态提交门禁](https://github.com/ganjmeng/ComfyArt/pull/1122#issuecomment-7406575149) · [结构化回执](receipt.json)

## 异简报付费历史

2026 年 11 月的 #889 旧记录为「听潮弈社围棋应用 UI，异于星穹剑姬角色物料」。归档 PNG 尺寸 768×1360，实付 US$0.0585。左侧角色套装当前未有对应右侧三图；早期是另一简报的实付单图。 [历史账单](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/docs/qa/707-pilot/spend.json)

![ComfyArt 异简报历史实付 PNG](https://raw.githubusercontent.com/ganjmeng/ComfyArt/9db927553255a86a232e4efd698da977db7cac9e/docs/qa/707-pilot/game-art.png)

## 旧合并的门禁修复

精确候选现为 `33e470db`。旧门禁的两项失败是循环内过早校验总数及全零摘要占位。修复后 46 项定向测试通过，前端产物与父提交一致。正式原版门禁退出 1，5,800 项单测通过、26 项跳过、E2E 202/214。TypeScript 和前端构建通过。全部 13 条剩余失败与裸主干旧失败的测试名逐项一致，新增 0 条。 归档的源码、前端树、回执 SHA-256 和 ZIP CRC 已核对。 [测试修复](https://github.com/ganjmeng/ComfyArt/commit/33e470db444740599e24b03d94db38f1d298da3d) · [完整门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47750131876)
