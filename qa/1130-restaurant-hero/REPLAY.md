# #40 SOLA Hearth 首屏主视觉，完成尺寸复验

候选 `e90f2433d71824a4f982a1309d83e59570571bce` 在原生 Chromium 通过。落图回执、实际 PNG、聊天完成句三处均为 **2560×1440**。历史完成句使用的是计划尺寸 `2048×1152`。本轮只回放已冻结的餐厅首屏主视觉，真实供应商调用与新增费用均为零。 [精确提交、源码与前端树](fixture/pins-candidate.json) · [脱敏回执](EVIDENCE.json) · [Chromium 日志](browser.log)

![候选原生画布及修正后的 Done](04-native-placement.png)

## 入口和审批

按页面 `data-skill="restaurant-website"` 点击技能卡，并核实会话芯片为「餐厅网站创建器」，排除了历史误点相邻 Premium Website 的路径。按冻结的两张问卡提交 A/A/A/A → A/A。首轮是柴火炭烤海鲜、炭火暗调高级餐厅、在线订座按钮、中文为主，第二轮是仅按钮、不写规则，以及首屏不放菜单。两张卡均零预选，每题可自填，第二张卡回答前没有供应商报价或提交。 [正确技能入口](00-restaurant-chip.png) · [第一张问卡](01-1-native-questions.png) · [第一张后半部分](01-1b-first-card-scope.png) · [第二张问卡](01-2-native-questions.png)

一次原生 Start 返回 HTTP 202。替身接收一条 `16:9`、`2k` Flare 文生图，零参考图上传，`wait_generation` 确认成功落图 1 张，随后正常结束，无自动继续。共享文本目标自检返回 `skip`，本次交付数量由供应商提交、落图回执和画布三处独立确认。 [单行报价](02-one-quote.png) · [任务回执](EVIDENCE.json)

## 冻结原件与文案

候选画布 PNG 与历史 `60baabb35b93aa3b81d4fe3eedf6f5ab86b26ff5` 实付原件逐字节相同，SHA-256 为 `d934e7320f10ecd628fdf99ab32ca3887d601ddc8bf597f2554948ef7ecc1309`。该餐厅原件的历史实付为 US$0.09。供应商提示词未完整冻结，脚本按原问卡答案重建。脚本将含旧像素和模型全名的历史 Done 句原样交给真实应用，界面显示交付像素和短名 `GPT Image 2.6 Flare`。 [历史原件](https://github.com/ganjmeng/ComfyArt/blob/83f6c2753f8982fa23ac91a2827db37082ccd91c/qa/pr1130-60baabb3/ws_b7ac32535bb1_0.png) · [历史核账](https://github.com/ganjmeng/ComfyArt/pull/1130#issuecomment-7395981737)

![候选完成文案](03-actual-completion.png)

本次通过的交付范围是餐厅首屏静态图片。可编辑 CTA、订座交互、季节菜单与整页网站仍待单独验收。

## 复跑

使用包含已构建 `dist` 的干净 `ComfyArt` 检出和已安装的浏览器测试依赖。冻结目录需包含 `turn1-card.json`、`turn2-card.json`、`chat-text.txt` 及原件 PNG。脚本清空继承环境和使用临时 HOME，借同一套 #30 夹具只允许回环。可通过 `INTERIOR_PYTHON`、`INTERIOR_CHROMIUM`、`INTERIOR_PYTHONPATH` 指定本机依赖路径。从 `review-assets` 根目录运行下面的命令。 [冻结目录](https://github.com/ganjmeng/ComfyArt/tree/83f6c2753f8982fa23ac91a2827db37082ccd91c/qa/pr1130-60baabb3) · [回放脚本](fixture/replay.py)

```bash
fixture="$PWD/qa/1130-restaurant-hero/fixture"
bash "$fixture/run.sh" /path/to/candidate/ComfyArt "$fixture/pins-candidate.json" "$PWD/qa/pr1130-60baabb3" /tmp/sola-hearth-replay
```

归档入口使用共享夹具复验通过。 [复验日志](fixture/portable.log)
