# #1226 · 从外部 ZIP 到原生 SONA 裁片

两个同名 QA ZIP 分别描述两种既有裁片规格。选择第二份后，Composer 发送精确 Skill ID。回环模型按实际选择调用 `skill(read)` 读取 `SKILL.md` 和附带的 `mosaic.json`。随后通过公共 `get_canvas`、`create_frame` 和 `place_image` 使用同一张实付原件完成裁片。

![外部 Skill 经原生对话完成可编辑裁片](composer-delivery.jpg)

两次独立 Chromium 的两份业务回执相同。220×205 铝镁合金裁片与第二份 ZIP 的声明一致。原始图片仍是已实付的 2560×1440 PNG；其形状与文件在重开后保持，SHA-256 仍为 `fe91c4b178b5fa6b65c9255c31f88a395794338819a0ec4fff5d751e5007c58f`。画板 1× 实下 PNG 在重开前后相同，两轮同 SHA-256 `39d024c1a7458b5dcfe0674dc0bd0e402d73dcfefbdca6787ea1ab7de3f08877`。该回放通过真实窗口、文件导入、对话、工具路由和 Chromium 导出执行，规划由回环模型脚本驱动。新增供应商询价、上传、任务和费用均为零。

[回执](receipt.json) · [实下 PNG](sona-shared-crop.png) · [共享工具 Draft](https://github.com/ganjmeng/ComfyArt/pull/1231)
