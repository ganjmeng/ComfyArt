# 星穹剑姬 · 真实开屏审图与原生文案

复用真实透明锚点，只上传对应的一张 RGBA。官方 Qwen Edit 一次原生确认，真实任务实扣 US$0.03，账单、WaveSpeed 钱包和应用 Usage 一致。供应商及原生画布的原始 PNG 字节相同，1080×1920。前阶段透明锚点和本开屏累计 US$0.064。

![Lovart 真正的开屏与 ComfyArt 的实付 HOLD](paired-raw-hold.jpg)

同一简报和选择，两边各自从此前的角色锚点延伸。ComfyArt 原件保留银紫头发、白金护甲和窄紫色内衬。背景仍是浅色云景，角色站姿偏静且剑垂下。Lovart 有鲜明的圣殿结构、抬剑动作和明确的光效层次。实付图也嵌入了错误的拉丁字样，尽管提交提示明确无文字。原生交付尺寸与字节自检通过，视觉为 HOLD。

![真实原件在原生画布的落板和参考](02-splash-background-and-accepted-source.png)

零费原生排版复用原 PNG，使用可编辑遮罩覆盖原有错字，设置独立的「星穹剑姬」与「全新限定 即将上线」，刷新与 1× 导出通过。标题之外 y≥341 的像素逐点保留。此回放用等义措辞绕开当前 `画布` 被误判为新建图片请求的问题；背景与动作仍维持 HOLD。

![修正标题后的原生可编辑排版](native-layout/native-splash-editable-screen.png)

[实付原件](supplier-original.png) · [实付正规化回执](receipt.json) · [真原件的原生排版回执](native-layout/receipt.json) · [1× 排版导出](native-layout/splash-editable-copy-export-1x.png)

使用原中文措辞时，旧候选的原生回放留下错误的“缺 1 张”提醒。共享 goal parser 修复后，同一输入和真原件通过完整流程，1× 导出仍为 1080×1920，SHA-256 为 `4c76649c94abbbf9dc075a83d3bc50d89ee6fd0cfe396a940c9d0f42e072ea64`。提供两份原生 JUnit 和 42 项定向回归。实付生成的视觉维持 HOLD。 [旧候选原生红例](layout-original-red/terminal.json) · [修复候选回执](layout-original-green/receipt.json)

```bash
COMFYART_REPO=/path/to/pinned/ComfyArt \
  COMFYART_TEST_PYTHON=/path/to/test/python \
  SPLASH_LAYOUT_ALPHA=/path/to/approved-anchor.png \
  SPLASH_LAYOUT_OUT=/path/to/new-replay-folder \
  bash fixture/replay.sh
```
