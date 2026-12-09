# #37 LinkedIn C · 独立冷重开与 320px 实测

在精确 6fd4c3dd328242ab28ec387721c5d4cd44c65f39 用已经归档的右侧实付方向板重放已发布职位试排。关闭初始浏览器 context，启动新 context，打开同一本机项目，真实点击原生工具栏下载 PNG 1×。下载的 1584×396 PNG 与 54aff8f95b05ab97ecd3e7072c4c0a0a473821e1c08fdc0708c7d6163a55a78c 逐字节一致，重开前后的四张原生设备预览也逐字节一致。 [冷重开截图](cold-download-toolbar.jpg) · [验收回执](receipt.json)

![新 Chromium context 重开后的原生 PNG 1× 下载界面](cold-download-toolbar.jpg)

## 两处实际 320×95 画布裁片

| 原生 view_canvas 裁片 | x=0 | x=252 |
| --- | --- | --- |
| 冻结成片 | ![x=0 原生 MCP 裁片](actual-320-x0.png) | ![x=252 原生 MCP 裁片](actual-320-x252.png) |

| 原生编辑文字 | 画板字号 / 字重 | 两处 320px 的实测墨高 |
| --- | --- | --- |
| Product Lead / · AI Creative Tools | 50 / 400 | 每词 10px |
| Turning AI ideas into / shipped product growth | 35 / 700 | 两行各 9px |
| Alex Chen | 44 / 400 | 9px |

两个裁片中，职位两行间净留白为 6px，职位至价值主张为 2px，价值主张至姓名为 4px。墨迹来自共享工具恢复同图层开关的最大 RGB 通道差，阈值 16。收据中的 14 个原生像素是职位至价值主张的原尺寸距离，对应约 3.4px 的理论投影。实际渲染计数以表格为准。简报的三个字段维持完整。 [测量明细](receipt.json)

当前右侧 C 仍是未选中的本机可编辑预览。Lovart 初轮三方向板与历史已选 C 的两个阶段均锁了原件摘要供对照。回放只加载右侧真实已付方向板，外部请求与费用为 0。 [阶段及原件摘要](stage-reference.json)

## 复跑

独立 Git archive 入口在 tmpfs 启动测试，浏览器和服务器均限制回环。参数分别为精确仓库、右侧历史实付方向板、已归档统一左线的 native-02 目录、54aff8f9 原 PNG 和新输出目录。

    bash replay.sh <ComfyArt-git> <右实付方向板.png> <native-02> <54aff8f9.png> <新输出目录>
