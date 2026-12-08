# #992 六个技能入口和 Meta 阶段比例复核

主干 `9db927553255a86a232e4efd698da977db7cac9e`，本地候选 `61fbbe9e43a3153a310073760d61d2ce749c11c8`，构建树 `483dcd9ed6f4a5b1c152cbdd7715d680ae926f9c`。本次新增外部任务和费用均为零。

## 六项历史裁定

#992 的最早裁定列出了五组候选模板。随后 #1001 取回 Lovart Home Featured 的五个表单，撤回可见预设和 Style 选项。Product 与 Design 在 `c44a16a0` 批准保留输入、示例和自由意图路径。实拍来源为 `f4479456`，与 `c44a16a0` 的源码和构建树相同。Logo 未进入这五个 Home 对照，另有 #981 独立取证。 [早期裁定](https://github.com/ganjmeng/ComfyArt/issues/992#issuecomment-6888538718) · [Product](https://github.com/ganjmeng/ComfyArt/pull/1001#issuecomment-6896108560) · [Design](https://github.com/ganjmeng/ComfyArt/pull/1001#issuecomment-6896105796) · [五对表单实拍](https://github.com/ganjmeng/ComfyArt/blob/970a3f026ccc422e3dd3365b29b3de437ed1b3fb/992/home-form-f4479456-to-c44a16a0/README-PROVENANCE-PRIVACY.md)

| 技能 | 主干入口与后续验收 | 冻结范围 |
| --- | --- | --- |
| Logo 材质探索 | #981 独立表单无模板。#1053 合入自由问询、可选白模及材质阶段。 | 同案白模及材质产物已留档，终稿均 2048²，原始 Logo 上传字节缺档。 [入口复核](https://github.com/ganjmeng/ComfyArt/issues/981#issuecomment-6873840472) · [付费原件](https://github.com/ganjmeng/ComfyArt/blob/f7605d2e41c27bada39bf1b7c4289c48c747e01a/qa/1053-logo-material-originals/README.md) |
| Meta 广告 | #1058 合入自由询问版位、受众及素材，按锚点、方向板、选向与终稿顺序推进。 | 现有付费范围到右侧选向卡。左有 4:5 终稿，右未选向。 [付费原件](https://github.com/ganjmeng/ComfyArt/blob/a7bda2ebc4c91539fac2528a74285f44e2f46496/qa/1058-meta-ads-originals/README.md) |
| 小红书封面 | #1069 合入先比例和标题、再对视觉方向的两阶段问询。 | 同案各一张 3:4 实付封面，历史 Home 示例条数量有差异。 [付费原件](https://github.com/ganjmeng/ComfyArt/blob/6ebdfd273af6ebc1eae39aad1190bd3ea596fbc0/qa/1069-rednote-cover-originals/README.md) |
| 移动应用视觉 | #1067 合入需求问询、独立 IA 与五态确认，屏幕路径仍支持 9:21。 | 左三板、右两张签收 16:9 方向板及一张拒收板。 [付费原件](https://github.com/ganjmeng/ComfyArt/blob/5a5e590eadc2e03463a21f9d3c537e479a9d1150/qa/1067-brewnote-direction-originals/README.md) |
| Web 产品视觉 | #1079 合入自由接单、三张 16:9 方向板及后续选向，明确删除原四预设。 | 已签收三张付费方向板和真实选向卡。 [Product 终签](https://github.com/ganjmeng/ComfyArt/pull/1079#issuecomment-7377713787) · [QA 终签](https://github.com/ganjmeng/ComfyArt/pull/1079#issuecomment-7378208571) |
| 营销活动 | #1074 合入产品锚点、按渠道和方向分阶段确认。 | 左选小红书、右选抖音，各一锚三板并停在未选向。 [付费原件](https://github.com/ganjmeng/ComfyArt/blob/f9040fad8c7b7735fa34c5c623e250020d26a92e/qa/1074-campaign-direction-originals/README.md) |

当前六项都经 `applyRaw748` 的 example 路径，且正常入口为自由 Composer。Rednote、Mobile、Marketing 残留的旧预设定义在运行期清除，#986 记录清理事项。#1218 针对运动海报已有的两个真实媒体模板恢复次入口，适用条件与本票历史裁定不同。 [当前运行路径](https://github.com/ganjmeng/ComfyArt/blob/9db927553255a86a232e4efd698da977db7cac9e/src/skillRaw748.ts#L73) · [#986](https://github.com/ganjmeng/ComfyArt/issues/986) · [#1218](https://github.com/ganjmeng/ComfyArt/pull/1218)

## Meta 阶段比例

冻结的 AEROBREW Mini 两边均始于 4:5 Feed 意图。Lovart 方向板为 2048×1152，横向三格并包含优惠与保障文案。ComfyArt 历史付费方向板为 1712×2144 的 2×2 竖板。左侧方向 2 已交付 1440×1800 的 Feed 终稿，右侧停在零预选方向卡。左侧缺独立锚点原件。右侧历史锚点为 1831×2289。候选中的 1:1 锚点是 #1088 的待签产品方案。 [冻结原件和账务](https://github.com/ganjmeng/ComfyArt/blob/a7bda2ebc4c91539fac2528a74285f44e2f46496/qa/1058-meta-ads-originals/README.md) · [#1088 既有草案](https://github.com/ganjmeng/ComfyArt/pull/1088)

| Lovart 历史实付原件 | ComfyArt 历史实付原件 |
| --- | --- |
| ![Lovart 的 2048×1152 横向三格方向板](https://raw.githubusercontent.com/ganjmeng/ComfyArt/a7bda2ebc4c91539fac2528a74285f44e2f46496/911/lovart-ai/20261202-meta-ads/stage1-raw-2.png) | ![ComfyArt 的 1712×2144 竖向四格方向板](https://raw.githubusercontent.com/ganjmeng/ComfyArt/a7bda2ebc4c91539fac2528a74285f44e2f46496/qa/pr1058-6a936dd1/raw-2-direction-board.png) |

原样输入是一行 `4:5 · Feed`。候选用已有 `stage` 字段区分 1 产品锚点、2 方向板、3 投放素材。单独输入短版位选项产生相同比例误绑定时，独立方向板回到 16:9 默认。带独立画幅要求的混合文字保留 planner 指定的方向板比例。明确要求「全部图都用 9:16」覆盖阶段默认，且在 relay 缺少原文时继续保留已确认的比例。

| 回放输入和阶段 | 主干准备完成的报价／提交 | 本地候选准备完成的报价／提交 |
| --- | --- | --- |
| `4:5 · Feed`，锚点规划 1:1 | 1638×2048，4:5 | 2048×2048，1:1 |
| `4:5 · Feed`，方向板规划 16:9 | 1638×2048，4:5 | 2048×1152，16:9 |
| `4:5 · Feed`，方向板误沿用 4:5 | 1638×2048，4:5 | 2048×1152，16:9 |
| 方形 Feed、竖幅 Feed、Story 三个终稿比例 | 1:1、4:5、9:16 各通过 | 1:1、4:5、9:16 各通过 |
| 「全部图都用 9:16」，锚点和方向板 | 两阶段均 1152×2048 | 两阶段均 1152×2048 |

## 本地核验

测试经过正式的正文拼接、显式 `quote_plan`、报价准备、报价引擎、确认门与实际 `canvas._relay_run`。确认前零提交，确认后浏览器桥接收到唯一一笔本机模拟命令，形状引用及引用用途保持一致。桥接、目录、报价输入及确认使用本机夹具。此记录验证报价和提交协议，真实画面证据来自上面的历史归档。候选未运行新的 Lovart 或 ComfyArt 实付画面，也未达到正式角色签收及官方门禁。

在干净主干工作树仅替换候选测试文件后，以 `-k placement_label` 得到 3 失败和 5 通过。候选 802 项定向测试全通过，`npm run build` 通过。 [机器回执](receipt.json) · [主干记录](baseline.log) · [候选记录](candidate.log)

复跑红测可将候选的 `tests/test_meta_ads_creative_director_911.py` 复制到独立的 `9db92755` 工作树，运行 `python -m pytest -q tests/test_meta_ads_creative_director_911.py -k placement_label`。运行候选测试时在同一工作树执行下列命令。

```sh
python -m pytest -q \
  tests/test_meta_ads_creative_director_911.py \
  tests/test_meta_ads_ask_guard_1056.py \
  tests/test_agent_plan_ratio_scope.py \
  tests/test_quote_resubmit_1144.py \
  tests/test_product_packaging_flow.py \
  tests/test_logo_material_explorer_911.py \
  tests/test_rednote_cover_maker_1068.py \
  tests/test_mobile_app_visual_design_1066.py \
  tests/test_web_product_visual_design_911.py \
  tests/test_marketing_campaign_generator_911.py
npm run build
```

