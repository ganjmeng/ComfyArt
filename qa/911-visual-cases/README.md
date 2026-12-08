# #911 冻结视觉用例

[CASES.json](CASES.json) 记录原简报、确认答复、交付范围、Lovart 实际归档阶段及逐项审图条件。有可核对证据的条目还保留回执和原件指纹。

在 `review-assets` 工作树用 Python 3.11 或更新版本运行。

```sh
python qa/911-visual-cases/check_replays.py
python qa/911-visual-cases/check_replays.py taobao-product interior-architectural-visualization
python -m unittest discover -s qa/911-visual-cases -p test_check_replays.py
```

默认校验 `CASES.json` 的全部技能。某项缺失证据或证据为空时整批返回失败。只运行指定技能时仍可缩小回测范围。三条检查器测试覆盖漏档、空档和指定技能的旧用法。现有 49 项全量通过。 [全量回执](check-replays-20261208.log)

近期原生回放已加入冻结断言。晨屿锁定同一实付板与三处纸面修补的重开导出。M21 分别锁定单视频扣费和三个有序媒体的未验证混合计价。Loomi 保留实付尺寸 HOLD 与新版手机文字校核。LinkedIn 和稚拙锁定原件、原生派生 PNG 和未完成的视觉条件。YouTube 依次登记原板、取消、底图归档和排版回放。星穹剑姬的真实报价取消与 105 秒模拟等待各有回执，未登记真实横幅。 [逐项范围](../911-output-coverage/REMAINING.md)

野白核对原生 A/B/C 方向板和附属色板的重开 SHA，保留原会话未选及另页待答卡未自动恢复的观察。SONA 核对四张实付原件、暗色铭牌、八个可编辑文字层和重开后的移动与编辑。Pulse 核对 1152×2048 原生静帧、文案、手机缩览及三项未答动效。三组保留历史实付原件和其验收范围，原生回放均零供应商费用。 [野白](../1100-yebai-editable-abc-b0d10906/README.md) · [SONA](../1109-sona-four-native-artboards/README.md) · [Pulse](../1126-pulse-native-editable-static/README.md)

栖木咖啡新增 Lovart 八张只读原件的尺寸和 SHA 回执。野白另验从「历史对话」恢复同一待答卡和三张有序原件缩略图。LinkedIn 的 C 案比较预览核对头像区、320 px 裁切及重开，方向卡仍未选；星穹剑姬的横幅试排核对双真源与两层文案，剑尖、斜掠剑光及建筑纵深保留 HOLD。最新 49 项包含 335 条回执检查和 503 条媒体检查。 [栖木咖啡](../1019-lovart-eight-originals-20261208/README.md) · [野白继承待答卡](../1100-yebai-history-card-recovery/README.md) · [LinkedIn C 案](../1118-linkedin-native-c-comparison/README.md) · [星穹剑姬横幅](../1122-xingqiong-native-banner-study/README.md)

在同一冻结库新增 LinkedIn C 案职位行的 320 px 红绿守卫、营造同实拍编辑与尺寸反例、布艺裁切仍缺画内剪刀的量化反例，以及 M21 普通上传的路径身份核对。 [LinkedIn C 案](../1118-linkedin-c-mobile-readability/README.md) · [两项审图](../911-native-vs-generated-hold-20261208/README.md) · [M21 上传身份](../1098-normal-upload-identity/README.md)


脚本离线核对已归档回执和媒体 SHA-256，并直接读取冻结 PNG 和 JPEG 原件的宽高。回执位于 `qa`，媒体直接引用 `qa`、编号工单或历史 PR 的归档目录。北岸一号用已签收的付费原件校验账务与最终提交的收口尺寸。桐灯核对静帧原件、上板 PNG、静音 MP4、费用和移动尺寸播放回执。包装用例核对四张原件与两次批准，也验证拒绝外盒后只记录三张上板。人像用例绑定同一上传的三张付费原件，并保留七分身裁切未达到要求的审图记录。蜡笔案例绑定已合入的同源双侧真图和历史账务。KuroBrew 核对付费锚点、取消的第二份报价，以及使用同一原件的两次确认回放。历史棚拍与模特底图核对原件、提示词和操作者记录，保留当时的对照范围。棚拍 C 另核对草稿的 Chromium 上板回执，保留历史 880×1184 原件尺寸和字节。AURA·K 片头固定一张已签收静帧与待确认的动效问卡，保留两边的字标选项。SOLA Hearth 核对两张首屏原件、真实报价及候选回放，保留正确技能入口、单张范围和实测 2560×1440。换装核对两张有序参考、历史供应商账务与旧尺寸拒绝，确认现 Draft 用同字节成品落图。照片对半海报核对 Lovart 付费源照、成品与历史积分。浏览器回放用这两张图作固定响应，验证分段批准、取消、PNG 原件与刷新恢复。KAIRO 商品场景核对共享原图、两侧历史实付成品、同一报价与提交提示词、一张落板记录和两边账务。照片对半海报另核对官方 DeepSeek 两次首卡试跑的 5→3 问询和规划估费。浏览器复跑入口及准备步骤在对应条目的证据报告中。审图按每项冻结范围复核构图、材质、排版与成套一致性，效果通过仍以真实交付、产品与设计签收、账务及发布验收为准。

风格迁移与蜡笔肖像另验项目参考准备。原生 Chromium 从项目参考栏附入同一原件，核对用途、对应角色、一次报价和一次批准，以及历史实付成品的原字节落图。蜡笔肖像另验桌面 `@`、刷新、手动放到画布及 390×844 触屏。本地回环本次新增费用为 $0。 [蜡笔肖像](../project-reference-preparation-bca5e579/REPORT.md) · [风格迁移](../style-transfer-reference-bca5e579/README.md)

TaktFlow 方向板与三图换人补录历史签收原件。TaktFlow 保留问询差异和最终选向卡中资产的实际语义顺序。换人分开记录正式单张交付与诊断费用。照片对半海报补验完成历史的同任务回执，以及第二标签页实时更新。 [TaktFlow](../1079-web-product-originals/README.md) · [换人](../1082-person-swap-originals/README.md) · [双标签页恢复](../1194-realtime-history-cc4c874c/REPORT.md)

MORA 手冲壶另核对同一简报下单张产品锚、待答锁定卡及历史诊断账项。 [两侧原件与回执](../1083-commerce-strategist-originals/README.md)

出租屋改造封面和 SOLVÉA 促销主视觉补录已签收的历史真图。封面保留实际分割构图、原件尺寸与两轮账务，单独记录此前误触发的视频。促销图保留两侧文案与配色答项，以及右图仅用文案表达赠品的差异。 [封面](../1065-cover-design-originals/README.md) · [促销主视觉](../1087-promo-ecommerce-originals/README.md)

标志材质、人物设定和产品广告片补录已签收的历史真图。标志材质保留三视白模与单视白模的交付差异、两边终稿和两笔账务。林汐角色设定配对的是主板，扩展板为右侧另一次批准。SONA Air Pro 验到多视角概念锚点和未提交的方向卡，也保留左侧独立微距板及早期失败轮的账务。回测直接读取原始 JPEG 的宽高，不转换格式。 [标志材质](../1053-logo-material-originals/README.md) · [林汐角色设定](../1057-character-sheet-originals/README.md) · [SONA Air Pro 锚点](../1061-product-tvc-originals/README.md)

AEROBREW Mini 与回声山谷音乐节补录历史真图和账务。广告保留横向三方向、竖向四方向、Lovart 选向后的主视觉和右侧未提交的选卡。音乐节保留两侧四维方向板、同 2:3 的两张终稿和右侧当时的一次误重发费用。 [广告](../1058-meta-ads-originals/README.md) · [音乐节](../1063-poster-compiler-originals/README.md)

栖木咖啡品牌识别保留五张历史签收对照，右侧独立原件指纹可追溯，当前归档可检查展示图。包装设计保留右侧三张付费成片和左侧入口证据，左侧情绪板和获准 Master SKU 已取回，默认广场卡来源待核。咸奶油冰拿铁封面从原付费 Lovart 画布的单图下载补取左侧 1536×2048 PNG，和右侧 1664×2224 实付原件分别核对。 [品牌识别](../1027-brand-identity-visual/README.md) · [包装](../1051-packaging-originals/README.md) · [小红书封面](../1069-rednote-cover-originals/README.md)

截图闪剪视频核对了滑板参考图，以及从 Lovart 原画布补取的四张 2048×1152 PNG 和 ComfyArt 的四张 2560×1440 实付静帧。归档保留未确认自启、选图标签错位和零费修复的历史账目，验收范围止于未提交选图卡。 [原件和回执](../1072-flash-cut-stills/README.md)

KOVA Pulse 营销活动补齐两侧各一张夹克锚点和三张实付方向板。归档保留左侧选小红书、右侧选抖音的实际选择，以及两边的未提交选向停点。 [原件与账务](../1074-campaign-direction-originals/README.md)

BrewNote 移动应用视觉从 Lovart 原画布取回三个方向的 PNG，从 WaveSpeed 已签收的任务取回 ComfyArt A/B。付费原件、拒收 C 的旧账和零费用问询复测分别记录。多角度耳机补录四张 Lovart 实付原件及右侧中文首报价的签收边界，后段替身请求只保留流程证据。 [BrewNote 原件](../1067-brewnote-direction-originals/README.md) · [多角度耳机报价回测](../1003-multi-angle-first-quote/README.md)

声屿 SONA 官网核对四张 Lovart 原图、ComfyArt 自家同源四张实付图和一张实付规格补图。首轮规格缺三值留作反例，新规格板和其它三张组成双审静态对照。五个原件均有 SHA 回测，保留缺源拒绝及 Continue 用例。Loomi Studio 横幅核对 Lovart 方向板、无字底图与 ComfyArt 2560×1440 本机排版成品，保留安全区像素差和两次确认。正式签收待验。 [SONA 当前实付与原件回放](../1109-sona-specification-repair-b53bd57/README.md) · [SONA 历史缺源和 Continue](../1109-sona-originals-and-replay/README.md) · [Loomi Studio 横幅](../1110-youtube-banner-originals/README.md)

#21 到 #25 补录木语工坊前后对比和几何标志、晨屿横幅方向板、M21 同源视频报价、野白创作者方向板。真实历史原件与本机替身分别记录，保留三阶段选图、尺寸覆盖、先报价后提交、选向停手及双页恢复。M21 左侧止于未批准报价，未生成视频。 [翻新对比](../1092-kigu-before-after/README.md) · [几何标志](../1094-kigu-logo-original-and-replay/README.md) · [晨屿横幅](../1096-morning-isle-board-and-replay/README.md) · [2D 动画](../1098-anim-2d-originals/README.md) · [野白电台](../1100-creator-identity-originals/README.md)

新增五个有实际 Lovart 原件的用例，并为 CRT 规格补齐原件与工作流回执。姿势裂变、游戏美术和 LinkedIn 的历史 ComfyArt 实付原图单独保留异简报范围。营造、布艺和稚拙插画收录于身份核验档，待同范围成片对照。 [全部索引](../911-output-coverage/REPORT.md) · [身份复核](../unranked-skill-identity-88237e6b/README.md)

蜡笔人像原照另用于普通 Agent 项目真实 Ctrl+V。核对粘贴事件、浏览器重编码前后像素、实际保存文件 SHA-256、刷新用途与 `@` 复用。人像七分身另锁定只重做一张的原片、报价行、构图和肩包验收。 [剪贴板回测](../project-reference-native-clipboard-5c85bbb9/README.md) · [七分身验收](../1108-single-three-quarter-acceptance/README.md)

#31 七分身增加两张单独批准的 WaveSpeed 付费原件，复验图供应商原件与落板下载的 SHA-256 相同。归档保留原版对照、严格七分身审图未通过、单槽参数修复和真实账务。 [七分身两次实付](../1108-paid-single-three-quarter/REPORT.md)

#31 补录第二张实付原件的零费收尾回放和单张全身原片实付。中央回测验证原片和裁片哈希、生产落板终态和账目。单张裁片定性通过，正式技能全量仍待验。 [收尾回放](../1108-portrait-closeout-5eb2cd61/README.md) · [全身与裁片](../1108-paid-full-capture-5eb2cd61/REPORT.md)

当前回放覆盖 49 项。M21 核对真实静音转绘原件、实际媒体轨道和同任务原生重放。LinkedIn 保留双侧方向板、物理尺寸偏差和具名阶段。新增三项分别核对营造同源实拍与派生终稿、布艺纹理与准确方图、稚拙插画具名真实 PNG 和旧失败账。双侧同案、逐阶段审图与正式签收按覆盖台账区分。 [49 项通过回执](replays/frozen-49-20261208.log) · [验收台账](../911-output-coverage/REPORT.md)

野白保留两个独立编辑色板、四张实测小屏截图和既有零预选停点；包装记录来源卡歧义，排除九张左图的决定保持。 [野白](../1100-yebai-mobile-palette-b0d10906/README.md) · [包装](../1047-lovart-source-card-provenance/README.md)

新增耳机三阶段原件、保留 HOLD 与抽图范围，SONA 双尺寸重复相同的原生 PNG，以及星穹剑姬原横幅与原生稿的裁切、轨迹和 ROI 测量。 [耳机](../1003-multi-angle-historical-stages/README.md) · [SONA](../1109-sona-native-hero/README.md) · [横幅](../1122-banner-geometry-audit/README.md)

这一轮补入换装原件的精确尺寸与亮色印墨数据、YouTube C 真板底边截断以及星穹横幅的泛光前后和恢复 SHA。 [换装](../1119-native-exact-portrait/README.md) · [YouTube](../1110-youtube-c-boundary-1d06dd0c/README.md) · [横幅](../1122-native-banner-glow-study/README.md)

新增星穹全身稿的原生 PNG、剑尖像素证据及 Chromium 双回放。三项身份待核技能另锁定五张 Lovart 近缘卡的模板及尺寸，同案原件仍缺。 [横幅三联图与原生重开](../1122-native-whole-character-banner/README.md) · [671 卡来源复核](../911-lovart-related-card-provenance-20261208/README.md)

晨屿 B 案新增同一实付来源的 21:9 宽屏和独立手机画板，锁定直接居中裁切失去 CTA 的反例和原生重开回放。 [宽屏、手机与原生重开](../1096-morning-isle-b-native-breakpoints/README.md)

新增野白 320/390 触控全屏和倍率反例，以及 SONA 原生 HTML 预览的首屏→规格、三档布局与重开键盘回归。 [野白](../1100-yebai-native-mobile-b0d10906/README.md) · [SONA](../1109-sona-native-cta-specs/README.md)

动态海报增加两语实际模板原片播放、默认 Composer 回归与源码候选指纹。 [默认入口、模板原片和回放](../1126-motion-template-entry-a85b592e/README.md)

共享画板倍率的主干及 #1202 同规格原生回放，锁定两种画板、PNG/JPG 与三档实际下载尺寸。 [精确导出倍率原生回执](../1201-raster-scale-native-873c634/README.md)

增加触控适应选中前后及 SONA 普通页内锚点的独立页、原生 Preview 和画布 Interact 对照。 [触控缩放](../touch-fit-selection/README.md) · [SONA](../1109-sona-anchor-portability/README.md)

Meta 三阶段报价、真图方向板和 Pulse 同 dist 官方 Gate 均已绑冻结回执。 [Meta](../992-meta-phase-61fbbe9e/evidence/README.md) · [Pulse](../911-goal-gates/48009014768-1218-shared-exact.public.json)

Loomi 用真实背景和旧贴片完成两次移动端压力回放。换装保留移除式印花修订和只用参考的反例。KuroBrew 冻结字标测试同时约束报价和转接。 [Loomi](../1120-loomi-mobile-edge/README.md) · [换装](../1119-native-print-registration/README.md) · [KuroBrew](../1178-applied-wordmark-release-1d542a87/independent/FIX-REPORT.md)

SONA 两路原生定位与 PDF 真实渲染已入档。 [SONA](../1109-sona-native-fragment-9a160bdc/README.md) · [PDF](../1201-raster-consolidation-ac1b75cc/README.md)

M21 官方只读三组报价及共享准入回执、稚拙插画两次真实来源的局部可编辑试画已锁入回测。 [M21](../1098-m21-mixed-qualified-quote/AUTHENTICATED-PRICE.md) · [今日续命](../1213-native-two-hand-study/README.md)

M21 完整 Reference 报价链路与布艺同源局部放大已入冻结回放。 [M21](../1098-m21-reference-authority-a433b633/README.md) · [布艺](../1215-fabric-native-local-cover/README.md) 原版官方 Gate 退出 1，Python/浏览器/Node 通过 6661/214/462。 [精确回执](../911-goal-gates/48018975207-m21-reference-official.public.json) 测试修复 be44c45a 定向98/98，双版本受控复现与便携回放封存。 [两项修复](../1098-m21-gate-recovery-be44c45a/README.md) 第二轮原版 Gate 退出 0，Python/浏览器/Node 通过 6662/215/462。 [复验回执](../911-goal-gates/48022008235-m21-reference-recheck.public.json)

本轮 #6 原件、#39 可编辑链边、#25 真板双入口，以及独立正式头和原件校验均已入回测。 [真实范围](../911-output-coverage/REPORT.md)

包装两真实历史阶段、显式同窗锚点、全身横幅保护区域和组合报价并发回执均入冻结校验。 [逐项范围](../911-output-coverage/REPORT.md)

默认全表回放核对冻结数 49。少整项、缺档、空档或回执未断言字段均失败。新增两个反例在旧脚本复现，当前 5 项单测与整表通过。 [验证回执](checker-hardening-20261208.json)

本轮复验固定了组合源码、构建树与回放范围，公开归档仍含 49 项。 [组合回执](../911-meta-quote-shared-4c54d1d3/integration-receipt.json) · [原版制品](../911-goal-gates/48041001734-911-meta-quote-join-exact.public.json)
