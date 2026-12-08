# 星穹剑姬横幅 · 真实归档素材原生试排

固定 2048×1152、右侧角色与左侧两层原文「星穹剑姬」「全新限定 即将上线」。用已付 ComfyArt 透明角色锚点作为主角，用已付 HiDream 开屏上方无人物的圣殿裁片作为背景。两张原件以各自独立的可编辑原生图层呈现，重开后与归档逐字节相同。Lovart 的并列图是历史实付横幅原件等比缩览。此次供应商报价、提交和新增费用均为零，新的实付横向供应商原件仍待完成。

![左右均为 400 px 宽，Lovart 实付原件和 ComfyArt 原生试排](lovart-vs-native-400px.jpg)

| 验收点 | 证据与判定 |
| --- | --- |
| 人物与近景 | 原生画布直接保留银紫发、白金肩甲、面部和紫水晶细节。头至大腿近景在右侧清楚，姿态偏静态直立，仍待对齐 Lovart 的转身挥剑和强侧光。 |
| 剑及场景 | 三尖护手可见，剑沿原始静态姿势向左下，尖端出画。圣殿拱纹和立柱来自已付原件，光层偏暗，缺少 Lovart 的左下紫光扫掠、中景反射石阶和远端明亮拱环。动作、完整刀尖和场景纵深继续 HOLD。 |
| 排版与 400 px | 两句黄金色原生文本分层，400 px 缩览的实测可见字形高 34 与 13 px。笔画落在深色左侧，与右侧人物无像素重叠。Chromium 通过一次实际改标题、改回原文及恢复。 |
| 导出 | 编辑后恢复，并将保存快照在新项目标识下打开。浏览器原生 1× 导出为 2048×1152 PNG，与第一次原生导出逐字节相同。 |

![重开后的原生画布截图，显示精确画板尺寸](native-banner-reopened.jpg)

成片 SHA-256 为 `9b0294f5a15f24cc53d3b3ae3ba9bb9a0a04bb8238daf02956446573751f2b88`。重复运行得到相同像素文件指纹。重开保留既有透明锚点 `ca4c9b54…` 与开屏 `3dc02f56…` 的原字节。这条独立回放只核对共享原生画布路径及静态试排范围。原始报价取消记录、实付开屏尺寸 HOLD 和正式横幅审批各自保留。 [原生回执与 SHA](evidence.json) · [Chromium 回执](browser.xml) · [布局参数及冻结文案](case.json) · [历史横幅台账](https://github.com/ganjmeng/ComfyArt/pull/1122)

## 本机回放

使用干净的 `cab4557f` checkout、两张固定原件、本地 Chromium 和仓库测试依赖。浏览器路由和进程网络均限制在本机回环。

```bash
bash run.sh /path/to/pinned/ComfyArt \
  /path/to/qa/1122-xingqiong-real-alpha-3052e0ff/supplier-original.png \
  /path/to/qa/1122-real-hidream-splash-8a63b236/supplier-original.png \
  /tmp/xingqiong-native-banner-replay
```

可用 `BANNER_QA_PYTHON`、`BANNER_QA_PYTHONPATH` 和 `BANNER_QA_CHROMIUM` 指定现有环境。完整 1× 原生 PNG 和可重开快照保留在本机测试输出，当前目录保存缩览、回执、对照与脚本。
