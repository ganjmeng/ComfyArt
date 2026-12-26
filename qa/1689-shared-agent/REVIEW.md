# 共享设计 Agent 验收索引

对应 [#1689](https://github.com/ganjmeng/ComfyArt/issues/1689) 和 [PR #1690](https://github.com/ganjmeng/ComfyArt/pull/1690)。本页收录截至 `1e73d24` 原折叠区的 133 条记录，按问题分组。PR 正文保留近期记录和原有对照图。每项的检查范围、运行条件、实测限制以对应 Issue 评论为准。CI 记录仅说明对应提交的自动检查结果。

## 接手时先看什么

| 要核对的问题 | 从哪里开始 | 需要确认的证据 |
| --- | --- | --- |
| 换了方案后仍用旧文案 | `bot/agent_loop.py` 的 `_summary_parts`、`_shorten_result` 和 `compress` | 已确认的修改在两次压缩后仍可读，历史工具值没有混入用户决定。按调用 ID 对照原始回执。 |
| 外部包与内置入口表现不同 | 同一版本的 SKILL.md、同包设计文件、引用图路径与用户补充 | 分开核对正式参考图和风格示例，确认源文件、版本与题目一致。 |
| 小图看不清、漏条件或切字 | `view_canvas` 的目标宽度预览、`get_canvas` 的可见文字搜索 | 先盲读再查文字层，在实际交付尺寸核实价格、单位和限制条件。 |
| 提示已完成但交付不齐 | `export_artboard` 原始回执、实存文件和最新画板版本 | 逐一对照份数、尺寸和内容。冷开下载并核实文件摘要。没有改动的成功稿无需重复导出。 |

## 本次定向回归

测试位置为 `tests/test_design_context.py` 中的 `test_copy_checks_do_not_turn_past_export_values_into_user_instructions`。在配置好 ComfyArt 测试环境后，可单独执行以下用例。

```bash
python -m pytest -q tests/test_design_context.py::test_copy_checks_do_not_turn_past_export_values_into_user_instructions
```

复现时并行核对两张入场券，一张校验日期，另一张核对价格表。让失败回执先返回，然后换序。用户改期并确认新价格后，旧值只能用于追溯。检查压缩后的用户摘要、工具回复和未压缩原记录三处。最新一批的工具回复过长时，应得到完整且可解析的复核提示。包含受保护图像区域时，仍按该次调用保留已核实的区域。

## 技能验收口径

工具回归和审美验收分开记。逐项核对同一参考、简报与关键答项，取得两侧真实终稿，再记录独立盲评、保真与冷开导出结果。阶段稿、单侧实测和负例保留原结论。不要根据本索引的条目数推算通过率。

## 简报、问卡与对话恢复

- [a81a162](https://github.com/ganjmeng/ComfyArt/actions/runs/51551518545) [定位下划线章节](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8027596487)
- [eba787c](https://github.com/ganjmeng/ComfyArt/actions/runs/51544668044) [跨卡保留已选改稿](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8026487721)
- [5cb4483](https://github.com/ganjmeng/ComfyArt/actions/runs/51537183957) [跨轮保留多语言复查行号与计价指引](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8025199909)
- [923c488](https://github.com/ganjmeng/ComfyArt/actions/runs/51529496472) [目录和图注检索跟随简报改版](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8023985322)
- [46734c1](https://github.com/ganjmeng/ComfyArt/actions/runs/51528369755) [跨轮淘汰旧版规格](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8023795328)
- [68c8402](https://github.com/ganjmeng/ComfyArt/actions/runs/51526910035) [从长简报找回多级设计约束](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8023619487)
- [8d77067](https://github.com/ganjmeng/ComfyArt/actions/runs/51525926391) [优先保留选中方案的改稿要求](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8023418683)
- [4562db3](https://github.com/ganjmeng/ComfyArt/actions/runs/51514479386) [跨轮定位隐藏的使用条件](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8021395745)
- [528eac7](https://github.com/ganjmeng/ComfyArt/actions/runs/51495396364) [跨页并读保留末班时间](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8018268452)
- [a6af8da](https://github.com/ganjmeng/ComfyArt/actions/runs/51493948791) [E7 海报的跨轮交接和盲评](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8018067901)
- [6098de8](https://github.com/ganjmeng/ComfyArt/actions/runs/51492828029) [并行读取后保留设计规范和价目表](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8017827111)
- [0d50203](https://github.com/ganjmeng/ComfyArt/actions/runs/51486757760) [删除回放与 #1668 冲突已解决](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8016807236)
- [长对话保留下载摘要](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8008037859) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51432999382)
- [跨轮删除后的历史回放](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7998534387) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51370578872)
- a1ae70a3 [压缩后保留 CSV 复核参数，隔离旧单元格](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7986549334)
- c0d5b597 [简报换版清缓存](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7984640449)
- 69ad31d3 [长选项原文与审阅绑定](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7984447557)
- fff54dd1 [Spotify 小窗口原文分页](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7983719696)
- 58609e77 [Open Design 两包配色、字体、间距](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7983479652)

## 参考图选择与来源核对

- [62b0b75](https://github.com/ganjmeng/ComfyArt/actions/runs/51558407604) [跨行参考图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8028681630)
- [f9f76c9](https://github.com/ganjmeng/ComfyArt/actions/runs/51545941243) [长参考册按章节定位原图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8026680362)
- [ffd76a5](https://github.com/ganjmeng/ComfyArt/actions/runs/51530643085) [保留最后核对的单张参考图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8024217839)
- [1c805ae](https://github.com/ganjmeng/ComfyArt/actions/runs/51522248361) [按跨行图注找到正式参考图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8022783052)
- [17c696d](https://github.com/ganjmeng/ComfyArt/actions/runs/51516668769) [换行图址优先于同名旧稿](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8021779652)
- [8ba44bd](https://github.com/ganjmeng/ComfyArt/actions/runs/51501259083) [外部 Skill 按正式简报选图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8019219742)
- [回读参考图的其他用途](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8013586082) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51467216973)
- [按匹配行找图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8013252064) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51465344760)
- [外部技能的 HTML 图库](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8013063686) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51464012657)
- [压缩后保留整张候选图与完整来源](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8007098901) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51426869771)
- [外部技能多图选材](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8006797495) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51424651006)
- [并行读取与独立选图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8004268144) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51408150886)
- [长对话保留选图依据](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8004003860) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51406673765)
- [参考图方向](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8002239932) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51396017864)
- [参考图色彩转换](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8001707903) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51391451695)
- [独立 Agent 选图、核价与离线交付 · 1f4740c9](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7993933114)
- [独立 Agent 选图与导出验收](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7992541803) 9d6df860
- [参考图复用](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7992340938)
- [按图定位原文用途](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7991900615)
- [原图复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7991666517)
- 1f9922c9 [校验上传参考图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7989636187)
- 38823507 [导出前核对用户原件](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7987898509)
- 6a9030b8 [核对聊天图和技能示例](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7987645557)

## 价格、日期与多语规格

- [d14eed5](https://github.com/ganjmeng/ComfyArt/actions/runs/51559702473) [每人与总价](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8028902212)
- [3715c0f](https://github.com/ganjmeng/ComfyArt/actions/runs/51552579313) [上午场次核对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8027800237)
- [ad65ce6](https://github.com/ganjmeng/ComfyArt/actions/runs/51547105592) [核对译文尺寸名称](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8026890493)
- [9146101](https://github.com/ganjmeng/ComfyArt/actions/runs/51518806484) [核对双语费用条款可见性](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8022168522)
- [2614142](https://github.com/ganjmeng/ComfyArt/actions/runs/51513282200) [双版菜单内联样式与漏价](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8021197104)
- [b63252a](https://github.com/ganjmeng/ComfyArt/actions/runs/51488028358) [双语比例与单位](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8017069748)
- [多语价格与计费周期](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8015099333) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51476281759)
- [入场与开场时间](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8013749455) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51468308756)
- [多语限值与公差](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8012487257) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51460548971)
- [多语规格和价格配对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8011395222) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51453917441)
- [多语活动时间复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8010246252) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51446662673)
- [表格相邻数字复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8004531189) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51409799625)
- [多语标价分组校对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8003011239) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51399742380)
- [多语商品尺寸与两轮盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8000960699) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51386522685)
- [多语温区和容差](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7999287377) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51375459391)
- [多语同币种异价](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7999099151) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51374248967)
- [双语规格复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7997785267) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51365793107)
- [币种复核与英法盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7996867904)
- [双语票价隐藏副本校对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7996620939) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51358261865)
- 41ae5c50 [表格导出核对被挡价格](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7987136211)
- 1b31bab7 [横版转窄屏核对错价与重载导出](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7986781510)
- a219cb20 [按列核对标签、时间和价格，拦截两处错价](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7986340000)
- f7a4341a [局部改价保留字样，两档盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7985033190)

## 缩略图、对比度与排版

- [6b45ef4](https://github.com/ganjmeng/ComfyArt/actions/runs/51556779183) [保留灰阶与透明键](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8028455583)
- [b3329de](https://github.com/ganjmeng/ComfyArt/actions/runs/51533541995) [检查半透明文字对比度](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8024659160)
- [8429031](https://github.com/ganjmeng/ComfyArt/actions/runs/51511461289) [ZIP 配色批注与缩图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8020868125)
- [dcf6a31](https://github.com/ganjmeng/ComfyArt/actions/runs/51510454618) [画板底色与缩图盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8020724569)
- [7cd013e](https://github.com/ganjmeng/ComfyArt/actions/runs/51505880153) [陶艺展隐藏旧版，检索重开取正式图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8019967264)
- [5770115](https://github.com/ganjmeng/ComfyArt/actions/runs/51483178246) [ICC 审图与登船口](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8016229492)
- [与 #1556 统一对齐、描边与富文本改稿](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8010603313) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51448926030)
- [同边距下检查构图留白](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8008594805) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51436428731)
- [灰阶明暗复查](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8003765550) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51405068614)
- [系列审图保留指定宽度](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8003235530) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51401497971)
- [批量审图保留调用序号](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8001942692) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51393019827)
- [修复 Agent 灰阶白图和大幅线稿预览](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8001488513) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51390018225)
- [缩图改稿定位](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8000081943) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51380224004)
- [三折页单面验读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7998793259) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51372225557)
- [缩图网纹盲评](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7997123633)
- [缩图留白与外部 Skill 冷开导出](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7995367518)
- [色觉模拟与导览图盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7994454826)
- [跨画板核对缩图字号](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7992144767)
- 9e514f56 [导出后复查低对比文字](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7991408767)
- dfa07316 [核对缩图首读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7989874927)
- 75539285 [投屏前检查暗部和远读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7988502642)
- 0b102797 [复核图片压字与时间可读性](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7986961401)
- 5a9fc657 [实色遮挡提醒](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7986124217)
- 450c3672 [隐藏图层提示，三卡盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7984851196)
- 729ccace [文字越界复核与窄幅盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7983922203)

## 网页、导航与离线交付

- [e417f08](https://github.com/ganjmeng/ComfyArt/actions/runs/51555386285) [零字号入口复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8028204930)
- [8f51c13](https://github.com/ganjmeng/ComfyArt/actions/runs/51538636279) [网页放置后按回执复查](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8025478166)
- [594315d](https://github.com/ganjmeng/ComfyArt/actions/runs/51534747827) [弹窗内的页内导航](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8024918734)
- [7d49beb](https://github.com/ganjmeng/ComfyArt/actions/runs/51519882968) [预订入口文字被隐藏时撤回确认](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8022368964)
- [窄屏按钮透明时提示复查](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8019441542) [38002a9](https://github.com/ganjmeng/ComfyArt/actions/runs/51502305827) [390a181](https://github.com/ganjmeng/ComfyArt/actions/runs/51502577158)
- [bf405b4](https://github.com/ganjmeng/ComfyArt/actions/runs/51496964680) [中文网页重开与图片定位](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8018509586)
- [2ebc1ca](https://github.com/ganjmeng/ComfyArt/actions/runs/51478081041) [离线页面目标](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8015457510)
- [窄屏导航与触控入口](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8012728257) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51461875894)
- [询问并校对必要入口](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8008301479) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51434629894)
- [跨进程重开核对 HTML](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8007829643) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51431680851)
- [折叠区文案](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8007625815) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51430374358)
- [离线页预订入口复查](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8007390082) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51428819336)
- [逐个核对菜单跳转](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8001233449) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51388344592)
- [多语锚点一致性](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7999659373) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51377887085)
- [窄屏导航隐藏入口](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7999494996) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51376814495)
- [导出首屏盲读](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7998288415) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51369029799)
- [网页复核提醒](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7998019601) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51367327843)
- [双语图片替代文字与正文联检](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7995604004) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51351595646)
- [窄屏表格复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7994187659)
- [外部 Skill 原图随静态 HTML 交付](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7993586104)
- [定位网页表格隐藏的价格和适用条件](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7993286441)
- 98975ed3 [逐菜单核对入口名称](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7991172668)
- 2364e555 [按 CSV 校验各版网页表头](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7990124978)
- ab0f5fd2 [长网页放置后继续复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7989373302)
- ec5f5b9a [按 CSV 校对网页翻译](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7989096579)
- 7ee8afce [多语言网页文案检查](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7988841561)
- 6d5c2c40 [核对网页表格与技能包 CSV](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7988160716)

## 画板定位、裁切与 PNG 验证

- [aa7de77](https://github.com/ganjmeng/ComfyArt/actions/runs/51549725155) [单色 PNG 核对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8027350867)
- [0cac739](https://github.com/ganjmeng/ComfyArt/actions/runs/51543279596) [不同编码的重复套图提示](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8026259122)
- [3de2888](https://github.com/ganjmeng/ComfyArt/actions/runs/51541852553) [逐项核对 PNG 尺寸和份数](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8026043300)
- [1842683](https://github.com/ganjmeng/ComfyArt/actions/runs/51532551192) [核对保护区遮挡](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8024479401)
- [c2ac7f3](https://github.com/ganjmeng/ComfyArt/actions/runs/51508137054) [SEA GLOW 双尺寸验收排除参考图](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8020317563)
- [a745423](https://github.com/ganjmeng/ComfyArt/actions/runs/51507073776) [按 PNG 尺寸清单核对交付，无需另写数量](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8020153303)
- [手机裁切核对](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8004855933) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51411962220)
- [拦截全透明画板](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-8002752597) [CI](https://github.com/ganjmeng/ComfyArt/actions/runs/51398429027)
- [画布读数与图层平移](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7993047581)
- [修正旋转图层的单轴移动](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7992846064)
- 09e2d2b7 [复用原图裁切边界](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7987377027)
- 13da02ba [参考图等比居中与位置回执](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7985223741)
- 8bb45dc2 [区分重复 PNG 和有意副本](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7984273307)
- 2a871d3a [参考主体裁切与旋转复核](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7984107422)
- 6689403f [PNG 缺行补黑与 4K 回归](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7983321409)
- d3c38006 [PNG 解码和多帧拦截](https://github.com/ganjmeng/ComfyArt/issues/1689#issuecomment-7983200132)
