# 49 项 Skill 验收索引 · 2026-12-14

[机器清单](status.json) · [冻结表](https://github.com/ganjmeng/ComfyArt/blob/19ca1f800ead6670fab7af8a09ff601adb14f8df/qa/skill-status-4ab5ac5d/README.md) · [共享验收](https://github.com/ganjmeng/ComfyArt/issues/1226) · 主干 2b7bcb1f

按冻结顺序核对 49 项，更新 19 条已关闭旧稿的去向。当前 28 项实现已合，21 项对应 19 份不同草稿。#1099、#1103、#1105 共用 [#1400](https://github.com/ganjmeng/ComfyArt/issues/1226#issuecomment-7700433116)，勿重复合入 #1401。#1174 指向集成分支。

**证据范围**沿用冻结表逐项记录，25 项成品、20 项阶段、4 项缺件。[后续交接](https://github.com/ganjmeng/ComfyArt/issues/1226#issuecomment-7715847191) 为 26 / 20 / 3，多出的一对尚待逐案原件核对。旧备注仅供查找证据。未重新签收审美或冷开导出。

## 需要区分的对照

- #1214 有同参考、同简报的 [Lovart 通用 Agent 对照](https://github.com/ganjmeng/ComfyArt/issues/1226#issuecomment-7672976820)，待确认指定 Skill 入口。
- #1215 复验了[实付原图](https://github.com/ganjmeng/ComfyArt/blob/23836c956be04719d23d9beada334d154ee940a1/qa/911-identity-case-inputs/fabric-collage/paid/raw/supplier-original.png)与[同源局部放大](https://github.com/ganjmeng/ComfyArt/blob/23836c956be04719d23d9beada334d154ee940a1/qa/1215-fabric-native-local-cover/native-book-local-1x.png)。二者 SHA-256 匹配[原回执](https://github.com/ganjmeng/ComfyArt/blob/23836c956be04719d23d9beada334d154ee940a1/qa/1215-fabric-native-local-cover/receipt.json)，外接矩形占比 44.75% → 59.93%，右侧 200 × 1024 像素一致。剪刀尖仍缺。两张均来自 ComfyArt，不能证明 [Lovart 零参考配对](https://github.com/ganjmeng/ComfyArt/issues/1215#issuecomment-7697009107)。未重新生成或冷开。
- #1019、#1097、#1213 仍待补件。先查历史，避免重复付费。

## 逐项追踪

|编号|Skill 与任务|当前实现|历史 PR|冻结范围|冻结备注|
|---:|---|---|---|---|---|
|1|[animated-poster #1138](https://github.com/ganjmeng/ComfyArt/issues/1138)|[#1174 草稿](https://github.com/ganjmeng/ComfyArt/pull/1174)|同左|阶段|静帧可比。ComfyArt 已复测 6 秒回绕，仍缺 Lovart 动画及整包自主交付。|
|2|[product-to-packaging #1106](https://github.com/ganjmeng/ComfyArt/issues/1106)|[#1403 草稿](https://github.com/ganjmeng/ComfyArt/pull/1403)|[#1111](https://github.com/ganjmeng/ComfyArt/pull/1111)|成品|八份原件核对通过。主干纸纹版冷开同字节。缺背面、顶面、独立空托和双案评审选择绑定。|
|3|[portrait-studio #1108](https://github.com/ganjmeng/ComfyArt/issues/1108)|[#1399 草稿](https://github.com/ganjmeng/ComfyArt/pull/1399)|[#1112](https://github.com/ganjmeng/ComfyArt/pull/1112)|成品|七分身接近膝线，单张修订后仍需整组三张核对配饰、暖度和取景。|
|4|[taobao-product #1089](https://github.com/ganjmeng/ComfyArt/issues/1089)|[#1298 已合](https://github.com/ganjmeng/ComfyArt/pull/1298)|[#1090](https://github.com/ganjmeng/ComfyArt/pull/1090)|阶段|双方按方向板对照。尚缺 Lovart 选向后的正式交付。|
|5|[ppt-visual #1133](https://github.com/ganjmeng/ComfyArt/issues/1133)|[#1134 已合](https://github.com/ganjmeng/ComfyArt/pull/1134)|同左|阶段|原项目仍提示 Agent Plus。缺 Lovart 同阶段 16:9 发布会封面。|
|6|[crt-interface #1135](https://github.com/ganjmeng/ComfyArt/issues/1135)|[#1136 已合](https://github.com/ganjmeng/ComfyArt/pull/1136)|同左|成品|183 层静图重开同字节。两组评审认为 Lovart 的角色操作更清晰。批量回放使用脚本。|
|7|[interior-architectural-visualization #1137](https://github.com/ganjmeng/ComfyArt/issues/1137)|[#1139 已合](https://github.com/ganjmeng/ComfyArt/pull/1139)|同左|成品|主干已按实测尺寸修正完成文案，待最新版本独立冷开核验。|
|8|[crayon-sketch #1131](https://github.com/ganjmeng/ComfyArt/issues/1131)|[#1132 已合](https://github.com/ganjmeng/ComfyArt/pull/1132)|同左|成品|同一肖像，两边历史答复不同。#1289 更新说明，尚缺新说明的真实出图。|
|9|[premium-website #1123](https://github.com/ganjmeng/ComfyArt/issues/1123)|[#1407 草稿](https://github.com/ganjmeng/ComfyArt/pull/1407)|[#1149](https://github.com/ganjmeng/ComfyArt/pull/1149)|阶段|代码与素材可查。缺双侧整站交付和整体审美签收。|
|10|[studio-model #1101](https://github.com/ganjmeng/ComfyArt/issues/1101)|[#1398 草稿](https://github.com/ganjmeng/ComfyArt/pull/1398)|[#1107](https://github.com/ganjmeng/ComfyArt/pull/1107)|成品|历史签收为 C，默认 A 仍待整案审美复核。|
|11|[ai-model #1102](https://github.com/ganjmeng/ComfyArt/issues/1102)|[#1390 草稿](https://github.com/ganjmeng/ComfyArt/pull/1390)|[#1104](https://github.com/ganjmeng/ComfyArt/pull/1104)|成品|核对肩宽、发型和视线，近景派生与付费源分开记录。|
|12|[logo-animation #1127](https://github.com/ganjmeng/ComfyArt/issues/1127)|[#1128 已合](https://github.com/ganjmeng/ComfyArt/pull/1128)|同左|阶段|双侧静帧，本机 MP4 单列。未取得双侧供应商动效。|
|13|[restaurant-website #1129](https://github.com/ganjmeng/ComfyArt/issues/1129)|[#1130 已合](https://github.com/ganjmeng/ComfyArt/pull/1130)|同左|阶段|网站素材与代码阶段。缺实际订座和完整站点复验。|
|14|[clothing-swap #1115](https://github.com/ganjmeng/ComfyArt/issues/1115)|[#1392 草稿](https://github.com/ganjmeng/ComfyArt/pull/1392)|[#1119](https://github.com/ganjmeng/ComfyArt/pull/1119)|成品|3:4 适配稿冷开一致。小尺寸下眼部反差偏低。|
|15|[photo-split-poster #1192](https://github.com/ganjmeng/ComfyArt/issues/1192)|[#1406 草稿](https://github.com/ganjmeng/ComfyArt/pull/1406)|[#1193](https://github.com/ganjmeng/ComfyArt/pull/1193)|成品|原生 1200×1600 下载已验。几何构图和旧回执计数差异待复核。|
|16|[lifestyle-scene #1084](https://github.com/ganjmeng/ComfyArt/issues/1084)|[#1085 已合](https://github.com/ganjmeng/ComfyArt/pull/1085)|同左|成品|历史单张。确认的质感数量不同，复核主体尺度与水雾。|
|17|[style-transfer #1075](https://github.com/ganjmeng/ComfyArt/issues/1075)|[#1077 已合](https://github.com/ganjmeng/ComfyArt/pull/1077)|同左|成品|原生排版已减少底部墨迹。区分历史成图和修订版的审美结论。|
|18|[web-product-visual-design #1078](https://github.com/ganjmeng/ComfyArt/issues/1078)|[#1079 已合](https://github.com/ganjmeng/ComfyArt/pull/1079)|同左|阶段|双方方向板已存，均未正式选向。|
|19|[person-swap #1080](https://github.com/ganjmeng/ComfyArt/issues/1080)|[#1082 已合](https://github.com/ganjmeng/ComfyArt/pull/1082)|同左|成品|留档单图。反差与姿态有差异，缺独立下载和供应商上传指纹。|
|20|[commerce-strategist #1081](https://github.com/ganjmeng/ComfyArt/issues/1081)|[#1083 已合](https://github.com/ganjmeng/ComfyArt/pull/1083)|同左|阶段|锚点和未确认卡。待正式选向及电商成品。|
|21|[promo-ecommerce #1086](https://github.com/ganjmeng/ComfyArt/issues/1086)|[#1087 已合](https://github.com/ganjmeng/ComfyArt/pull/1087)|同左|成品|方形主视觉。赠品仅以文案呈现，缺落板下载指纹。|
|22|[cover-design-director #1064](https://github.com/ganjmeng/ComfyArt/issues/1064)|[#1065 已合](https://github.com/ganjmeng/ComfyArt/pull/1065)|同左|成品|单封面。复核斜切构图与接近对半分割的效果。|
|23|[character-sheet-design #1054](https://github.com/ganjmeng/ComfyArt/issues/1054)|[#1057 已合](https://github.com/ganjmeng/ComfyArt/pull/1057)|同左|成品|仅双方主板配对。独立变体只有 ComfyArt 留档，微小字样需复核。|
|24|[product-tvc-advertisement-generator #1060](https://github.com/ganjmeng/ComfyArt/issues/1060)|[#1061 已合](https://github.com/ganjmeng/ComfyArt/pull/1061)|同左|阶段|仅商品锚点。缺独立微距板与两侧 15 秒广告片。|
|25|[logo-material-explorer #1052](https://github.com/ganjmeng/ComfyArt/issues/1052)|[#1053 已合](https://github.com/ganjmeng/ComfyArt/pull/1053)|同左|成品|两阶段原件齐。白模数及取景不同，缺源标志上传指纹。|
|26|[meta-ads-creative-director #1056](https://github.com/ganjmeng/ComfyArt/issues/1056)|[#1058 已合](https://github.com/ganjmeng/ComfyArt/pull/1058)|同左|阶段|方向未确认，补同方向 Feed 与后续投放尺寸成片。|
|27|[poster-differentiated-compiler #1062](https://github.com/ganjmeng/ComfyArt/issues/1062)|[#1063 已合](https://github.com/ganjmeng/ComfyArt/pull/1063)|同左|成品|限原双阶段海报。后续延展卡未提交，不计入。|
|28|[brand-identity-director #1019](https://github.com/ganjmeng/ComfyArt/issues/1019)|[#1027 已合](https://github.com/ganjmeng/ComfyArt/pull/1027)|同左|缺件|规范修订可冷开。仍缺签收提交 d8849e2d 的五张独立原件。|
|29|[packaging-design-director #1047](https://github.com/ganjmeng/ComfyArt/issues/1047)|[#1051 已合](https://github.com/ganjmeng/ComfyArt/pull/1051)|同左|阶段|缺 Lovart 独立背面与场景配对，默认启动链待验。|
|30|[rednote-cover-maker #1068](https://github.com/ganjmeng/ComfyArt/issues/1068)|[#1069 已合](https://github.com/ganjmeng/ComfyArt/pull/1069)|同左|成品|单张封面，复核 1536×2048 与 1664×2224 的尺寸差异。|
|31|[flash-cut-video #1070](https://github.com/ganjmeng/ComfyArt/issues/1070)|[#1072 已合](https://github.com/ganjmeng/ComfyArt/pull/1072)|同左|成品|仅按四张静帧与选帧停点配对。冻结委托未包含视频。|
|32|[marketing-campaign-generator #1073](https://github.com/ganjmeng/ComfyArt/issues/1073)|[#1074 已合](https://github.com/ganjmeng/ComfyArt/pull/1074)|同左|阶段|锚点和方向板。需正式选向、胸标缩览和完整投放套装。|
|33|[universal-multi-angle-grid #1002](https://github.com/ganjmeng/ComfyArt/issues/1002)|[#1003 已合](https://github.com/ganjmeng/ComfyArt/pull/1003)|同左|成品|全套反例。线稿、格位和产品身份不符，保留 HOLD。|
|34|[mobile-app-visual-design #1066](https://github.com/ganjmeng/ComfyArt/issues/1066)|[#1067 已合](https://github.com/ganjmeng/ComfyArt/pull/1067)|同左|阶段|A/B 有记录。缺真实计时、数据与其余界面状态。|
|35|[product-website #1103](https://github.com/ganjmeng/ComfyArt/issues/1103)|[#1400 草稿](https://github.com/ganjmeng/ComfyArt/pull/1400)|[#1109](https://github.com/ganjmeng/ComfyArt/pull/1109)|成品|仅静态套装。#1225 已修页内定位，默认 Agent 整套交付仍需复核。|
|36|[youtube-channel-banner #1105](https://github.com/ganjmeng/ComfyArt/issues/1105)|[#1400 草稿](https://github.com/ganjmeng/ComfyArt/pull/1400)|[#1110](https://github.com/ganjmeng/ComfyArt/pull/1110)|阶段|缺双方有字正式横幅，C 的下缘裁切待修。|
|37|[before-after #1091](https://github.com/ganjmeng/ComfyArt/issues/1091)|[#1393 草稿](https://github.com/ganjmeng/ComfyArt/pull/1393)|[#1092](https://github.com/ganjmeng/ComfyArt/pull/1092)|成品|实付源尺寸、木纹与披露文案未过。原生修订重开同字节。|
|38|[logo-abstract #1093](https://github.com/ganjmeng/ComfyArt/issues/1093)|[#1394 草稿](https://github.com/ganjmeng/ComfyArt/pull/1394)|[#1094](https://github.com/ganjmeng/ComfyArt/pull/1094)|成品|可编辑稿 32/64 px 已复核。默认生成纸纹与笔杆仍待审。|
|39|[banner-design-director #1095](https://github.com/ganjmeng/ComfyArt/issues/1095)|[#1395 草稿](https://github.com/ganjmeng/ComfyArt/pull/1395)|[#1096](https://github.com/ganjmeng/ComfyArt/pull/1096)|阶段|方向板对照。仍缺双方 21:9 同方向终图。|
|40|[anim-2d #1097](https://github.com/ganjmeng/ComfyArt/issues/1097)|[#1396 草稿](https://github.com/ganjmeng/ComfyArt/pull/1396)|[#1098](https://github.com/ganjmeng/ComfyArt/pull/1098)|缺件|Lovart 停在 264 积分确认。缺完整视频与同参考范围复验。|
|41|[creator-identity #1099](https://github.com/ganjmeng/ComfyArt/issues/1099)|[#1400 草稿](https://github.com/ganjmeng/ComfyArt/pull/1400)|[#1100](https://github.com/ganjmeng/ComfyArt/pull/1100)|阶段|缺 Lovart 锁定 B 再生成的同阶段竖封。|
|42|[pose-fission #1113](https://github.com/ganjmeng/ComfyArt/issues/1113)|[#1405 草稿](https://github.com/ganjmeng/ComfyArt/pull/1405)|[#1117](https://github.com/ganjmeng/ComfyArt/pull/1117)|成品|02、03 的取景与自然步态需同时达标。|
|43|[motion-poster-generator #1125](https://github.com/ganjmeng/ComfyArt/issues/1125)|[#1126 已合](https://github.com/ganjmeng/ComfyArt/pull/1126)|同左|阶段|双侧仅静帧，缺约 6 秒动态终稿。|
|44|[live-promo-decor #1114](https://github.com/ganjmeng/ComfyArt/issues/1114)|[#1402 草稿](https://github.com/ganjmeng/ComfyArt/pull/1402)|[#1120](https://github.com/ganjmeng/ComfyArt/pull/1120)|阶段|缺完整贴纸交付及独立原件账单。|
|45|[linkedin-banner #1116](https://github.com/ganjmeng/ComfyArt/issues/1116)|[#1391 草稿](https://github.com/ganjmeng/ComfyArt/pull/1391)|[#1118](https://github.com/ganjmeng/ComfyArt/pull/1118)|阶段|缺原项目明确选 C 后的正式交付。|
|46|[game-art #1121](https://github.com/ganjmeng/ComfyArt/issues/1121)|[#1404 草稿](https://github.com/ganjmeng/ComfyArt/pull/1404)|[#1122](https://github.com/ganjmeng/ComfyArt/pull/1122)|阶段|已对照开屏。缺同锚确认后的横幅与其余成套交付。|
|47|[yingzao #1214](https://github.com/ganjmeng/ComfyArt/issues/1214)|[#1280 已合](https://github.com/ganjmeng/ComfyArt/pull/1280)|同左|成品|同原照同简报，Lovart 通用 Agent。未认定同名 Skill，招牌保真和审美待审。|
|48|[fabric-collage #1215](https://github.com/ganjmeng/ComfyArt/issues/1215)|[#1274 草稿](https://github.com/ganjmeng/ComfyArt/pull/1274)|同左|缺件|缺 Lovart 零参考方图。四张实图书封约 43–47%，59.93% 为原生局改。|
|49|[naive-illustration #1213](https://github.com/ganjmeng/ComfyArt/issues/1213)|[#1272 草稿](https://github.com/ganjmeng/ComfyArt/pull/1272)|同左|缺件|缺 Lovart 同案原件。两张 1024² 冷开一致，320 px 远手仍偏小。|
