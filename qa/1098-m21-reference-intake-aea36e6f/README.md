# M21 原生上传与 Reference 的范围限定回放

正常 Composer 依次上传原 M21、辅助 PNG、主 PNG。旧版将三个素材居中放到画布，后传图片覆盖视频。合成前端将两张图片放进项目 Reference 并加入草稿，画布在报价前只留原视频。两次均使用同一输入和相同的本机供应商夹具。

| 原版 `96f4db4`，正常上传后 | 范围限定候选 `aea36e6f`，正常上传后 |
| --- | --- |
| ![旧版在报价时让两张控制图叠在原视频上](before/native-mixed-quote.png) | ![项目 Reference 保留两张控制图，报价时原视频无遮挡](after/native-mixed-quote.png) |

打开参考栏后，第二张截图的 100% 视口右缘截去原视频最右侧约 22 个屏幕像素。画布视频形状和源视频字节在上传前后保持一致。 [准备态截图](after/native-prepared-references.png) · [旧候选回执](before/evidence.json) · [本次候选回执](after/evidence.json)

## 精确范围

| 对象 | 提交 | 源码树 | dist 树 |
| --- | --- | --- | --- |
| 原 M21 | `96f4db4aaef380229a08b23be729048365fa6491` | `e984ea589dee202d70950858c74ed4c86f2f1009` | `bd7f04ec71091a69c724d06eb642885e5afe6fce` |
| 本地回放 | `aea36e6f846850df1f8be29a2dcc2ead7daedbbe` | `49aa180c67cc450a4e20c99049cc15e8f48cb32a` | `ebcbd2d898ecb437fd5d91826faa9f9a849fffc4` |

以 `9db92755` 为三方比较基线，使用 `96f4db4` 与 `d90f0c18` 无冲突的 `src` 结果构建前端。M21 的 `api/`、`bot/` 及测试环境继续使用 `96f4db4`。完整集成仍有两个报价后端文件的冲突，官方宽门禁及其版本边界沿用各自记录。 [前端模块列表](frontend-modules.txt) · [可复用前端补丁](frontend.patch) · [候选对象](candidate.pins) · [三方合并日志](merge-tree.log) · [根因及已有 Draft](TRIAGE.md)

## 原生端到端记录

- 视频原件 960×960，附件和浏览器读取的 SHA-256 均为 `cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb`。两张 PNG 的原 SHA 也逐一核对。报价前两个独立参考卡、零图像形状、一个原视频形状。
- 实际聊天发送按用户的添加顺序为辅助 `loose:0`、主图 `loose:1`、原视频形状。模型上下文按会话的全附件编号显示为第三个附件。报价与提交均明确以 `[loose:1, loose:0]` 作为主图、辅助图，源视频只在自己的数组中占第一个位置。
- 110 积分估价等待确认，确认之前本机供应商接口零操作。一次继续后，同一组原件按锁定顺序上传，精确重报一次、模拟提交一次。历史单源实付视频作为本机模拟返回，在画布完成播放，下载 SHA-256 `0cecad0b96775a2c605ff0bdcbbdec906a2c5a4a175ddf77bc52e3ef03aa6a61`，960×960、30 fps、5 秒、无音轨。新增供应商任务和费用均为零，双图真实成片仍待验证。 [历史原件回执](https://github.com/ganjmeng/ComfyArt/blob/9149809c0ba3c013da72c72e50f5ea7aa7a1f684/qa/1098-m21-real-animation-5072e1d7/receipt.json) · [播放截图](after/native-video-playback.png)
- 本机复验 15/15 通过，含原生 Chromium。首轮记录保留了测试夹具旧有的附件序号假设错误。此后按实际 POST 和模型上下文动态校验全附件编号。 [JUnit](after/browser.xml) · [浏览器日志](after/browser.log) · [首次夹具记录](stale-fixture-first-attempt.log)

现有回放脚本校验提交、源树、dist 和原文件 SHA，启动回环服务。使用已归档的 M21、两张控制图与历史单源付费片。 [回放参数与固定哈希](fixture/CASE.json) · [运行器](fixture/replay.sh)

```bash
fixture/replay.sh EXACT_CHECKOUT M21_MP4 HISTORICAL_SINGLE_SOURCE_PAID_MP4 PINNED_CONTROLS_DIR NEW_OUTPUT_DIR
```

