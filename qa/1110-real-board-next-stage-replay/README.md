# #29 Loomi Studio 原生底图续接

当前付费右板仍然 **HOLD**。右侧首板任务 `49d200638d184c80ab5172f1520a615f` 的原始 PNG 为 2560×1440，SHA-256 `d8854004c294c8d37ffb1e18ab3fe8b0553bbf2161210feb539ca6097643f2d5`。三种结构和文案可辨，底部网格裁切、留白和模块完整度偏离左板。右侧实际方向卡仍待选择，未产生右侧无字底图或正式终稿。 [核心 issue](https://github.com/ganjmeng/ComfyArt/issues/1105) · [Draft PR](https://github.com/ganjmeng/ComfyArt/pull/1110)

Lovart 项目 `2vof1ou4ub5s` 首卡 A/A/A，依次是先出三方向板、完整三行、纯图形；二卡 A/A，依次是「品牌主导·大留白」「精确排版」。Lovart 的三张选项缩略图都使用同一张完整方向板。历史共扣 45 积分，方向板和无字底图均为 2048×1152，随后停在 `Code ready · Switch to Agent Plus`。 [原项目](https://www.lovart.ai/canvas?projectId=2vof1ou4ub5s) · [冻结问卡、原件、账务与原文](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner)

## 两个零费原生回放

同一精确提交 `1d06dd0c193e6540c267cb1253e19fcad4cd4305` 从广场进入，以原始 brief 零附件发送并从零预选的问卡提交 A/A/A。供应商替身将真实右板逐字节放上画布，方向卡三个预览都解码到同一形状。然后仅在独立回环项目里复用 Lovart 历史 A/A。两轮控制共外部供应商请求 0、费用 US$0。 [规范化回执](receipt.json)

![右付费原件在本机回放的方向卡](cancel/02-board-and-direction.png)

![原生精确排版选择](cancel/02-ask-text-mode.png)

**底图报价后取消**。同一形状以唯一的 `content` 参考进入一条 Sunburst Edit 底图报价，供应商格式为 `resolution=2k`、`aspect_ratio=16:9`、`images=["ref-1"]`。报价卡只是本机控制。原生 Cancel HTTP 202 和 `user_stop:quote_declined` 后底图上传、提交都为 0，方向板形状和原字节保持。 [回放回执](cancel/evidence.json) · [Chromium XML](cancel/browser.xml)

![方向 A 底图的本机报价](cancel/03-frozen-base-quote.png)

![取消后保留同一真实右板](cancel/04-base-cancel-kept-board.png)

**同源无字底图排版**。第二条回放仅向本机替身上传一次真实右板，指纹与所选形状一致。替身返回历史 Lovart 无字底图原始 PNG `5ac7d687…`。原生 `compose_banner_text` 输出 2560×1440，SHA-256 `f9b57981f4a37c6e2e5f5649c4cf54afb9d96d52898ec1d9d6db66ea57df8615`，与原冻结排版回归一致。三行实际墨迹变化共 24,236 个像素，边界 `[820,615,1347,818]`，完整位于最严格安全区 `[642,551,1918,889]`。这一结果证明原生引用和排版，实际右模型的无字底图与左侧带字终稿仍待取得。 [回放回执](compose/evidence.json) · [Chromium XML](compose/browser.xml) · [先前同指纹排版 PNG](https://raw.githubusercontent.com/ganjmeng/ComfyArt/380fdd32feb8e945a96a52982bbeef8e58487f5c/qa/youtube-banner-833169d/lossless-rgb/06-final.png)

![三张画布资产，依次为右侧方向板、左侧归档底图、原生排版](compose/05-final-canvas.png)

![同一无字底图的原生排版预览](compose/preview-of-local-composition.jpg)

## 真生成验收停点

Sunburst 的现行目录请求走 2K／16:9，内部契约核查宽高比误差不超过 1% 且长边达到目标下限，保留供应商实际 2560×1440 原件。正式阶段要分别记录该模型契约与 Lovart 2048×1152 图档的像素差异。修正下一张方向板的裁切可从现有共享画幅和选择板约束入手，要求三条完整小横幅各自留内边距，底部模块闭合并留底部呼吸区。实际图版待独立审图。 [现行图片尺寸约束](https://github.com/ganjmeng/ComfyArt/blob/1d06dd0c193e6540c267cb1253e19fcad4cd4305/api/mcp_tools/canvas.py#L595-L619)

右板获阶段接受并由实际用户选择方向与上字方式后，才进入正式底图报价。若确认 A/A，绑定届时真实右方向板形状和原件 SHA，官方报价只发一行 Sunburst Edit 2K／16:9、一个引用占位，核价时上传保持为零。正式 Start 用同一形状和内容参考，限一张无字底图，留原件、画布及账务。对画面先验左中留白与右侧笔触，再让现有原生排版记录安全区像素差。公开案例以阶段范围、可重跑证据和 Product/Design、QA、EL、精确 Gate 状态为准。 [现有共享前置断言](stage-targeted.xml)

## 复跑

在精确候选 checkout 中设置 `YTBANNER_RIGHT_RECEIPT` 为 `49d20063…` 的规范回执 JSON，其相邻目录存原始右板 `supplier-original.png`。设置 `YTBANNER_ARCHIVE_DIR` 为已下载的 Lovart 原件目录。使用 Python／Playwright 和本地 Chromium 执行以下两条命令，启动器建立回环网络并隔离环境。

```bash
bash /path/to/evidence/fixture/run.sh base-cancel /path/to/new-cancel-evidence
bash /path/to/evidence/fixture/run.sh base-compose /path/to/new-compose-evidence
```
