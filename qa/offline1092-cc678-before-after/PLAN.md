# #1091 Before & After 离线浏览器回放

左基线冻结在 `79aacfe4d43ae68f94a0772d852c7850c7779ccf`。题干按冻结截图，原始输入按 #1091。选项为 B 16:9 横版、B 加品牌名「木语工坊 KIGU」、A 加「效果示意 · 非实拍」。脚本不加载任何 Lovart 资产，也不访问原项目。 [任务票](https://github.com/ganjmeng/ComfyArt/issues/1091) · [冻结问询](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/04-turn1-result.png) · [冻结画布](https://github.com/ganjmeng/ComfyArt/blob/79aacfe4d43ae68f94a0772d852c7850c7779ccf/911/before-after/lovart/07-turn2-canvas-overview.png)

| 阶段 | 可核验契约 |
| --- | --- |
| 入口与问询 | 技能广场直达输入框。实际发送纯文、零引用、无预设。单张问询卡，三个原题，各自零预选。确认最终答案之前无价格请求、卡或生成提交。 |
| After 单态 | 标记本阶段独立活跃计划项。一行确认卡出现时零生成提交。用户点击开始后生成一张 2048×2048。真实 wait 读取落图 shape。 |
| Before 派生 | 第一张仍在画布，以其真实 shape 作为唯一内容参考。打开第二张一行确认卡时供应商提交总数为一。用户批准后产生第二张 2048×2048。核对上传数据散列等于 After 替身原件。 |
| 左右合成 | 两张单态图都仍在画布。以两张真实 shape 的顺序引用，用户批准第三张一行确认卡后生成 2048×1152。核对两份上传字节、浏览器原图尺寸和三张不同 shape。 |
| 收尾 | 累计三次本机生成提交，无自动新问询。截取三张原图均解码并实际可见的画布。脚本回复仅说明截图中的交付消息由 fixture 触发。 |

复用主仓库的技能广场、真实 chat、MCP、quote、paid guard、wait-generation 和浏览器回执，模型输出为确定性 fixture。供应商返回明确印有 MOCK 的纯色图片。问询质量的自然模型输出、真实画风、两态构图自然一致性、中文阅读性、真实费用仍由后续实际成品验收。KIGU 品牌与设计指令仅在回放 fixture。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./replay.sh /path/to/ComfyArt FULL_HEAD FULL_TREE FULL_DIST /path/to/new-result staged
```

脚本验证精确 Git 树，编译 loopback guard，使用干净环境。pytest 从外部装载仓库测试夹具，不写目标 checkout。独立可选 `unstaged` 模式保留原 brief、选项与报价，省去 active plan item，留存 guard 的实际响应作对照。

独立 `wrong-size` 模式仅让第三个替身返回 1600×900。核验真实 history 的 requested、provider、delivered、size notice；同一原件保留到画布，且一共只提交三次。

前端入口可额外重放。沿用 `replay.sh` 的精确候选 SHA、整树、dist 参数，把最后一个参数指定为 `plaza-composer`。 [当前候选入口截图](entry-cc678/plaza-entry.png) · [对照主干与重放参数](../offline1092-e5f-before-after/PLAN.md)
