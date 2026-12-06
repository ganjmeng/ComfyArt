# 北岸一号 #44 的原件回放与完成尺寸修复

使用同一条原生 Chromium 回放对比公开主干 `9db92755` 和修复候选 `e90f2433`。两边都用历史实付 Flare PNG 核对真实下载。供应商与规划器由回环夹具提供，本轮没有外部调用或新增费用。历史供应商提示词未留档，回放按当时确认的答项重建。 [机器记录](EVIDENCE.json)

| 检查 | 主干 `9db92755` | 候选 `e90f2433` |
| --- | --- | --- |
| 已交付 PNG | 2560×1440，历史原件同字节 | 2560×1440，历史原件同字节 |
| `wait_generation.delivered_size` | 缺失 | 2560×1440 |
| 用户看到的完成尺寸 | 2048×1152 | 2560×1440 |
| 原生 Chromium | 精确复现完成尺寸失败 | 通过，另在旧版 Local 路径通过 |
| 外部供应商调用 | 0 | 0 |

| 修复前 | 修复候选 |
| --- | --- |
| ![主干完成提示写入计划尺寸 2048×1152](main-done.png) | ![候选完成提示采用同一张 PNG 的 2560×1440](candidate-done.png) |

从技能广场进入，对四个零预选的可编辑问题依次选择人眼高度广角、暖橡木黄铜和金色黄昏、16:9、仅主视角。一次 Start 202，一次 Flare T2I 本机提交，16:9、2K、零引用、零自动继续。两侧回放均只生成并安放一张图，终态是 done。 [原生问询](candidate-intake.png) · [交付范围](candidate-scope.png) · [一条报价](candidate-quote.png) · [历史 PNG](../pr1139-72c799d7/ws_3127fd6d26e5_0.png)

![候选的画布交付](candidate-canvas.png)

完成尺寸取自落图媒体资产。混合尺寸或缺少交付证明时省略像素，保留比例与后续正文。对同一任务只采用最新等待回执。单位和标点在省略尺寸时随之整理。构建和类型检查通过。定向 Python 88 项通过、9 项跳过，循环守卫的历史断言在主干和候选都复现同一失败。 [候选定向测试](targeted-loopback.log) · [主干同一失败](base-loop-guard.log) · [主干 Chromium](main-browser.log) · [候选 Chromium](candidate-browser.log) · [旧版 Local Chromium](legacy-browser.log)

托管原版门禁已完成。精确候选的 17 项失败逐项匹配公开主干的已知失败，叠加三项共享修复的同产物集成退出 0，浏览器 E2E 215/215。 [两次全量门禁及逐项映射](gate/GATE.md)

两侧真实图片构图不同。Lovart 镜头更远，留有更完整的地面、壁炉和起居分区，窗外带冷紫暮色。ComfyArt 更靠近沙发与黄铜茶几，天际线和暖金反光更突出。历史签收范围是一张 16:9 起居厅主视角。 [左右真图](../pr1139-72c799d7/08-lr-compare.png) · [历史签收与账务](https://github.com/ganjmeng/ComfyArt/pull/1139#issuecomment-7406505732)

## 复跑

准备对应收据中的精确 ComfyArt 检出、已构建的前端、Chromium、Python 测试依赖及回环 TCP。在已检出的 `review-assets` 根目录运行下列命令。脚本调用同一份 #30 共用回环夹具。

```bash
fixture="$PWD/qa/1137-delivered-pixels-e90f2433/fixture"
history="$PWD/qa/pr1139-72c799d7"
bash "$fixture/run.sh" /path/to/ComfyArt "$fixture/pins-candidate.json" "$history" /tmp/interior-pixel-candidate budget
```

换用 `pins-main.json` 与相应主干检出可复现完成尺寸失败。候选可选 `legacy` 复跑旧版 Local。可以设置 `INTERIOR_PYTHON`、`INTERIOR_PYTHONPATH` 或 `INTERIOR_CHROMIUM`。
