# #26 SONA 官方规划抽查

在候选 `b53bd57bace00add57b20f75f9b6a733c3fc2f0a` 上，从原生广场输入同一条无参考图的 SONA Mini 2 简报。使用官方 DeepSeek Flash 规划。供应商图像接口留在本地回环替身，报价卡金额属于替身。未向任何外部图像供应商转发请求，未上传媒体、发起生成或进行额外出图。 [结构化摘要](SUMMARY.json)

真实规划器先读技能并检查空画布，然后询问交付形式、文案语言和比较基准。三题均未预选、都能自填，描述中出现了「推荐」。选择的含义与冻结 B/C/A 一致，包括三张独立分区图、中英混排、对比上一代。真实给出的选项位置是 A/B/A。 [问询截图](01-real-deepseek-intake.png)

![DeepSeek 生成的三个问题，均未预选](01-real-deepseek-intake.png)

规划器将产品锚点放在首位，Hero、核心卖点和规格对比三张 16:9 分区排在锚点之后，计划中都要引用实际锚点。它只为第一阶段的一张无参考锚图请求报价，原生卡随后已取消。实际规划为 1:1，应用 Auto 选 Seedream 5.0 Pro。既有的受控媒体对照使用 4:3、2K Flare 锚点，两条证据各自保留。 [报价截图](02-native-anchor-quote-loopback-price.png) · [取消后的空画布](03-native-cancelled-empty-canvas.png)

![真实规划产生的单锚点确认卡，金额由本地替身提供](02-native-anchor-quote-loopback-price.png)

共观察到五次官方模型完成请求。第一轮两次完成后，夹具因只查选项短标签而在问询处停下。第二轮把选项描述纳入匹配，用剩余三次完成请求走到报价并取消。供应商返回合计 82,504 提示 token 和 1,399 完成 token，含缓存计数见摘要。

## 精确复现

`replay/pins.json` 固定源码、整树与打包产物。需要匹配的干净工作树、项目测试依赖、Playwright 和 `/usr/bin/chromium`。

```bash
./replay/run.sh "$COMFYART" "$FRESH_DRY_EVIDENCE" dry
```

`dry` 测试请求边界，不联系供应商。经单次授权后，使用 `official` 模式与权限受限的 `SONA_PLANNER_AUTH` 文件。官方模式只允许标准 DeepSeek 模型列表和 Chat Completions。总次数至多五次，单次输出上限 3072 token，成功显示第一张图像报价后即取消。

已在固定源码上复跑打包后的离线请求边界，1 项通过。官方规划的输出由模型实时决定，重跑时选项文案与锚点方案可能变化。
