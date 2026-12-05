# #1134 PPT 封面与主干整合

本地候选 `d146b0dbbbc9ae87cce3e7a3fcc5eeeba3024797`。双亲为 #1134 `612eb471a0b6ed18801f08783dbcff827633e775` 和主干 `9db927553255a86a232e4efd698da977db7cac9e`，三方比较基点 `75bbb0529c6ca0ec4da50263f29439e6775fbdb9`。

冲突在 `dist/`，包括九组哈希资源的双重重命名和入口 HTML。合并后的源码重新执行 TypeScript 检查与 Vite 构建，第二次构建得到相同的 `dist` Git 树 `fae6fa0916eb446d2f0a700996c68e1d59e00cae`，共 148 个文件。PPT 契约源码和测试逐字节等于原 PR。主干的共享 Agent 循环、报价存储、扣费账本、Usage 对话框和中英文案逐字节保留。`api/wavespeed.py` 的共享尺寸处理与账务两侧修改正常三方合并。 [目录与打包标记检查](dist-checks.log)

定向回归 1,277 项通过，覆盖 PPT、CRT 的共享计划比率、尺寸裁切、WaveSpeed 适配器、报价重试和包装。相同候选另通过一条实际 Chromium 回放。 [定向结果](targeted.log) · [浏览器结果](browser.log)

## 同一 AURA·K brief

| 环节 | Lovart 归档 | ComfyArt 本机回放 |
| --- | --- | --- |
| 问询 | 一轮四题、零预选，可自填，风格首项带推荐标记。 [问询截图](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/03-turn1-top.png) | 一轮四题、零预选，可自填。共享处理移除脚本故意提供的预选及推荐标记。 [问询截图](question.png) |
| 报价及开始 | 归档中的问询免费，第二轮扣 15 积分，随后显示 Agent Plus 继续入口。 [归档流水](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/notes.txt) | 一条 9 积分模拟报价。Start 前发送零个生成请求，真实本机 Start 返回 202 后发送一个 `16:9 / 2k` 模拟请求。 [报价截图](quote.png) · [实际模拟请求](evidence.json) |
| 画布与原图 | 一张 1536×2048 的右侧产品主图，后续封面搭建停在 Agent Plus 继续入口。本轮回看现有主图，保留 335×448 的截图，页面预览为 512×683。 [本轮主图截图](lovart-existing-hero.jpg) · [归档画布](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/06-turn2-canvas.png) · [归档原图](https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/originals/turn2-01.png) | 一张 2048×1152 交付图。脚本故意提议 3 张 3:4，实际共享路径锁回一张。2304×1300 模拟校准图经裁切以 2048×1152 放入画布。 [模拟画布截图](mock-canvas.png) |

本次的实际供应商调用和费用均为零。AURA·K 的真实封面画质、标题排版及项目签署待验收。完整门禁另由整合工作树运行。
