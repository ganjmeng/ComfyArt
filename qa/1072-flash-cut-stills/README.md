# #12 截图闪剪视频 · 第一阶段静帧冻结归档

> 这是我的 16:9 横屏原图，请按流程先生成 4 种风格静帧候选让我挑选。

冻结场景为一张 1280×720 的无字横屏参考原件。滑板青年在湿街上腾空屈膝，从近地机位拍摄，路灯与蓝橙倒影向远处收拢。两边先用纯文本检查无图索图，再上传这一张参考图，最后停在四选一。Lovart 的四张候选现已从原付费画布逐张下载。左侧上传参考图的独立字节指纹仍缺。右侧存有上传参考原件、每张生成原图，以及引用此图的四笔报价计划。双方均未选定方向或收费生成视频。 [冻结简报、上传文案与左侧运行](https://github.com/ganjmeng/ComfyArt/issues/1070) · [共享参考原件](../pr1072-cb8bda28/input-16x9-reference.png) · [右侧参考图请求](../pr1072-cb8bda28/stage1-quote-plan.json)

![Lovart 实际画布中的四张候选静帧](../../911/flash-cut-video-lovart/07-stage1-canvas.png)

Lovart 从左到右是米色档案式剪影、红橙热图与蓝色人物、高光线条勾勒的金色骨架，以及黑底白色点云。四张在大致同一位置保留屈身、滑板和地面关系，使用轮廓、色彩和描线各自改变画面语言。热图与点云处理大幅简化了原街景，第一和第四张引入可见的档案或扫描图形记号，带有更强的实验成像感。原画布的四张候选现按相同顺序附入。余额由 1421 降至 1385，Stage 1 消耗 36 积分。 [Lovart 停在选图卡](../../911/flash-cut-video-lovart/06-stage1-card-more.png)

从原 Lovart 项目逐张选择静帧，通过图片工具栏下载。四张均为 2048×1152 PNG，保留下载字节、画布名称和独立 SHA-256。整个过程没有新增积分消耗。 [原项目](https://www.lovart.ai/canvas?projectId=2xmz8xnchfcw) · [原件指纹](receipt.json)

| Lovart 候选 1 和 2 | Lovart 候选 3 和 4 |
| --- | --- |
| ![风格1-收据复印编辑风](../../911/flash-cut-video-lovart/stage1-original-01-photocopy.png) | ![风格3-棕褐X光放射扫描](../../911/flash-cut-video-lovart/stage1-original-03-sepia-xray.png) |
| ![风格2-日光化灼烧底片](../../911/flash-cut-video-lovart/stage1-original-02-solarized.png) | ![风格4-点云LiDAR扫描](../../911/flash-cut-video-lovart/stage1-original-04-lidar.png) |

| ComfyArt 已付原件 | 可见变化 |
| --- | --- |
| [1 · 霓虹赛博](../pr1072-cb8bda28/stage1-still-1-openai-gpt-image-2.6-flare-edit-2fe47e3b211f.png) | 青蓝与品红招牌、湿地霓虹拖影，原滑手的深色轮廓仍突出。 |
| [2 · 粗颗粒黑白胶片](../pr1072-cb8bda28/stage1-still-2-openai-gpt-image-2.6-flare-edit-b6dddbd345b8.png) | 硬光、银盐颗粒和黑白反差重塑原街景，姿势和道路透视依然清楚。 |
| [3 · 手绘描线动画](../pr1072-cb8bda28/stage1-still-3-openai-gpt-image-2.6-flare-edit-b778fe87fb57.png) | 钢笔感轮廓和平涂色块简化人物、房屋和反射，保留蓝夜暖灯。 |
| [4 · 撕纸网点拼贴](../pr1072-cb8bda28/stage1-still-4-openai-gpt-image-2.6-flare-edit-b6d07b95f4b9.png) | 橙蓝色块、撕纸边与网点改造画面材质，反光、主体和街面仍可辨。 |

右侧四张更一致地保存原建筑、路灯、地面反光与低机位，用摄影、胶片、动画和印刷语言区分。左侧进一步把部分画面转成热成像和点云，追加了实验方向选择。两边的选项编号各自独立，回测应核对缩略图与实际生成结果。右侧的四张 2560×1440 原件以严格 16:9 原生分辨率签收，验收时登记的 2048×1152 是计划的比例目标。 [付费视觉核图](https://github.com/ganjmeng/ComfyArt/pull/1072#issuecomment-7367422263) · [右侧落板总览](../pr1072-cb8bda28/06-stage1-canvas-overview-recapture.png)

付费运行绑定 `cb8bda28`。原报价自动起跑，QA 未点确认，四笔 WaveSpeed Flare 编辑各 US$0.1035，共 US$0.414，较当时 US$0.40 上限多 US$0.014。此前浏览器中断花费 US$0，后续修复复测和视频任务花费均为 US$0。原运行还出现无图索图误报，付费后的未提交选图卡把 A/B 缩略图与标签对调。产品和设计保留原图的视觉签收，独立登记这些流程问题。 [四源核账](https://github.com/ganjmeng/ComfyArt/pull/1072#issuecomment-7367401636) · [付费运行原选图卡](../pr1072-cb8bda28/05-stage1-select-card.png) · [原始任务记录](../pr1072-cb8bda28/generation_runs.json)

修复后 `ec7bf882` 保留原图，复测到无图索图消息与续传参考图后的 42 积分报价。报价等候 10 秒未自启，增量 US$0，没有再走到新的付费选图卡。缩略图绑定修复由离线用例复核。最终签收 `7290aa75` 与合入提交 `0d342359` 沿用这组证据并通过门禁。回测核验原图、候选画布、引用链、账单和零视频边界。下一阶段需另行确认所选帧及视频生产。 [零费索图复测](../pr1072-ec7bf882/02-step0-no-selfcheck.png) · [十秒后的未确认报价](../pr1072-ec7bf882/03c-stage1-quote-card-after-10s.png) · [历史合并放行](https://github.com/ganjmeng/ComfyArt/pull/1072#issuecomment-7368367435) · [结构化回执](receipt.json)
