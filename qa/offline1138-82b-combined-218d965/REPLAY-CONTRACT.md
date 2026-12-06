# #1138 与 #1156 组合复验约定

左侧素材来自已有 `review-assets@d99f4ac967559464314d2e89f18bc36a2f7c4af1`。Lovart 原项目未重跑。锁定纯文桐灯、Q1 中轴，Q2 暖雾／瓶身反光／文字呼吸及自填，Q3 3:4。左侧自填接受 6 秒静音循环并排除品牌蓝与固定字体，推镜未选。Lovart 首张静帧自动扣 15 积分，后续视频卡报价 126 积分且未确认，未产生 MP4。左原件 PNG 1536×2048，SHA-256 `c7b97dfe300efd972f70efa822ff98cc205b5063884fef22d219b9095f82fc39`。 [真实左画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [原图](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/Rs3FIhZJfiBn7gJO.png) · [冻结记录](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/turn2-notes.txt)

| 轨迹 | 拟核验的可观测契约 |
| --- | --- |
| #1138 官方 4 秒 fixture | 同一原始 brief、一个零预选问询卡，明确确认 4 秒。答项前零价格/生成，单张整包确认卡。报价时 `source_step=1`，生成时按实际已落画布静帧 `placed_output`，两次本机供应商 POST，首尾帧引用同一原件 SHA。静帧 1536×2048，实际 `<video>` 确认可播放 3:4 四秒合成资产。区分底层媒体数与用户要的一张主产物限制。 |
| #1138 同 Lovart 6 秒对照 | 只修改显式确认时长并使用左侧自填原文，保留同语义 A/A+B+C+E/A。运行真实整包报价与两次模拟提交，同时读取浏览器 video 6 秒。只有本机合成 MP4；真实无缝及画风需要真实供应商产物。 |
| #1138 附加动效参考，被确定性拒绝 | 初问前零报价，提交后只有一条清楚的确定性能力拒绝；不出现价格卡、重试控件或供应商请求。旧 run Continue 返回 409，改输入发新 turn。 |
| #1156 服务器保护的普通图片命令 | 在 Chromium 真正处理 shared MCP 命令。服务器的确认以本机受控 fixture 喂给托管流程，受保护 command 消费、浏览器提交、服务器重新报价、task 与 holder 回执和账本均走产品。持平产生一次 POST，涨价在提交前 HTTP 409、明确未提交且金额为零。 |
| #1156 Stop 与不确定回执 | 在浏览器的实际提交 handler 已进入免费刷新报价，但模拟供应商还未收到生成时，通过真正 `/bot/chats/.../stop` 停止。需要捕获明确未提交、零供应商 POST。独立丢失实际浏览器成功回执的场景先让 loopback 供应商接受任务，再不投递浏览器回执，账本保持 `unknown` 金额空，同参数重调不发出第二个请求，已过期的同回执不能第二次处理。 |

[`launch-browser.sh`](launch-browser.sh) 在指定的既有 checkout 验证 HEAD、源码树和 `dist` 树后运行。所有网络由 loopback guard 限制，Chromium 按本机 host 过滤 HTTP，脚本从干净环境运行。真实费用 US$0。若要复跑同 Lovart 时长，使用 `POSTER_SECONDS=6`，可以设置 `POSTER_ARTIFACTS` 指向独立目录。不得将 mock 静帧、4/6 秒占位视频或试测报价视为实际成片或可比账单。

## 在其他 Linux 工作区重放

准备 Python 3.12 环境并按候选的 `requirements.txt`、`requirements-test.txt` 安装，再安装 `playwright==1.62.0`。准备可执行的系统 Chromium、`cc`、FFmpeg 与中日韩字体。将归档目录放在代码检出之外。脚本检查 Git HEAD、整树与 dist，编译本机回环限制，从干净环境启动测试，并保存到新目录。

```bash
POSTER_PYTHON=/path/to/venv/bin/python POSTER_CHROMIUM=/path/to/chromium \
  /path/to/archive/replay.sh /path/to/ComfyArt 4
POSTER_PYTHON=/path/to/venv/bin/python POSTER_CHROMIUM=/path/to/chromium \
  /path/to/archive/replay.sh /path/to/ComfyArt 6
```

`4` 跑固定四秒路径、确定性拒绝和四项普通图片回执，`6` 仅跑 Lovart 同答项路径。可用 `POSTER_ARTIFACTS` 指向新的结果目录。环境必须允许绑定回环端口。 `replay.sh` 独立验证为 6/6 与 1/1，两个 JUnit 在 `replay-verification/`。

脚本也识别含同一产品构建与比例夹具的 `5c1552afaaed910171957c255cc7322f53a6867d`。这个修订的两种模式也已复验。 [精确修订报告](../hosted1138-approval-gates/REPORT.md)
