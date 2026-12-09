# #37 LinkedIn C · 手机职位行局部试排

保留统一左线原生候选 `827fd93a…`，把同一职位图层排成 `Product Lead` 和 `· AI Creative Tools` 两行。原文、中点、字体、字重、颜色和左界都保留。字号由原生 35 增至 50 px。职位墨迹与下方价值主张相隔 14 个画板像素，320 px 缩览约 3.4 px。仍用原来的粗体白色来强调价值主张。

![原生 MCP 的 320 和 390 像素前后对照](exact-02/linkedin-role-320-390-before-after.jpg)

| 实际读数 | 原稿 | 局部试排 |
| --- | --- | --- |
| 320 px、x=0 / 252 的职位各单词墨高 | 7–8 px | 每词 10 px |
| 390 px、x=0 / 252 的职位各单词墨高 | 9 px | 11–13 px |
| 320 / 390 px、全部 253 个固定头像保留区模拟 | 归档未逐单词验 | 全部 253 个位置的每词至少 10 px |
| 头像保留区与现有文字 | 253 / 253 | 253 / 253 |

取同一画板隐藏职位层的像素作底，使用最大通道绝对差至少 16 的墨迹。前两行来自原生 Chromium MCP PNG。全量裁切在图框源像素上逐位置检查裁切和固定头像保留区，再以冻结的 Lanczos 方法逐词量测。姓名、两行价值主张、头像留白、底板纹理及来源不变。12,335 个变化像素都在 `[753,40,1300,144)`；隐藏职位层前后的底板 RGBA 逐点相同。真实 1584×396 导出为 `54aff8f95b05ab97ecd3e7072c4c0a0a473821e1c08fdc0708c7d6163a55a78c`，项目重开后的原生全尺寸预览及四张手机裁片均与重开前逐字节一致。 [PNG](exact-02/native-c-role-1x.png) · [回执](exact-02/receipt.json) · [Chromium 结果](exact-02/browser.xml)

第一次 `940e6df2` 的同一两行试排顶部为 y=32，真实 MCP 端点各词达到 10px，但全量 320 px 模拟中 `AI` 的最小墨高为 9px。只把职位图层向上移 3 个原生像素后的 `6fd4c3dd` 复验达到目标。保留第一次结果。 [第一次回执](exact-01/receipt.json) · [第一次 Chromium](exact-01/browser.xml)

本轮验证的是本机可编辑职位文字的可读性。真实 LinkedIn 头像与裁切、右侧用户选向和正式成片继续 HOLD。用户没有上传肖像。原历史成品、正式方向和供应商支出均未修改。

## 复跑

使用一致的 clean checkout 与已归档真实源，复用已归档的 LinkedIn 裁切夹具。 [夹具及其依赖说明](https://github.com/ganjmeng/ComfyArt/tree/3d4371aaa23ab96a5fb7a96659bb4cf33d587086/qa/1226-view-canvas-real-linkedin-crop-940e6df2/fixture)参数 `phase29` 使用上移后的最终局部试排和精确候选。参数 `phase32` 用于复现 940e 的局部 HOLD。

```bash
bash run.sh /path/to/clean/ComfyArt /tmp/linkedin-role-proof \
  /path/to/review-assets /path/to/1118-viewport-grid/native-02 \
  /path/to/linkedin-fixture phase29
```

受保护的本地临时目录由既有 Chromium 回环夹具隔离。运行不需要供应商认证。
