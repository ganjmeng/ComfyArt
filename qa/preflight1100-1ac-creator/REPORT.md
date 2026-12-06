# #1099 YEBAI LAB 同 brief 浏览器回放 · #1100

验收候选 `1ac6ab3ea79bc137164fe044fe19b1b42c06b48c`，整树 `ce61a3b274ff1ff46643508b428400cf62441c40`，打包树 `265c7e2ad9733cd548c2b21b674b45ce534a54a4`。使用实际 Chromium、应用 HTTP/MCP、报价和画布。所有 LLM 回复、供应商报价和图片由本机替身提供，真实供应商调用与费用为零。

## 冻结点对照

| 阶段 | Lovart 固定归档 | 当前 ComfyArt |
| --- | --- | --- |
| 问询 | 两张卡。字标／人设／肖像为 B/A/A。栏目／范围／示例标题为 A+B+C/B/A。搜图选择器用 Skip | 发送 04 截图可见的完整原始 brief，实际点击同样两组答案。两个卡各题均从零预选开始，询问期间价格、上传和提交均为零。进入方向板时引用为空。[第一张已选卡](frozen/01-intake-1-selected.png) · [第二张已选卡](frozen/01-intake-2-selected.png) |
| 方向板 | 三张 2048×1152 GPT Image Sunburst 实图，归档记录 45 积分支出。未观察到报价卡 | 一张三行确认卡，Start 前零生成。一次 Start 后三条 16:9、2k 的 GPT Image 2.6 Flare 本机 POST，三个不同 SHA 的 2048×1152 PNG 实际下载回读。12 积分为本机替身价格。[三行确认](frozen/02-before-start-1.png) · [生成请求和尺寸](frozen/evidence.json) |
| 停点 | 方向卡未选、提交按钮置灰、无阶段二独立资产 | 三项各关联自己已落画布的板和已加载缩略图。零预选、提交按钮置灰，观察期间只保留三次已批准生成。[三板和零预选卡](frozen/03-boards-direction-pending.png) · [方向卡](frozen/03-zero-preselect-direction.png) |

Lovart 方向卡实际显示 A「路线档案」、B「暗房田野」、C「田野笔记白」。冻结 README 将 A 标为「微线档案」，本回放使用界面标题。第二组示例标题问题的题干和未选项由夹具补全，选中的「城市微徒步 · 下班后的三公里」与冻结记录一致。方向板替身强调版式和实际字节路径，真实个人视觉系统的质感待生成验收。 [原 brief 和首轮问询](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/04-turn1-result.png) · [冻结说明](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/README.md) · [Lovart 三板停点](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png)

## 另一次本机继续验证

选择已落图的 A「路线档案」后打开一张新的一行确认卡，供应商已有的三条方向板提交保持不变。第二次 Start 后只追加一次 1:1、2k 的编辑生成。真实 MCP 将 A 的 shape 作为 `refs` 且 `ref_modes=["content"]`。实际供应商上传 SHA-256 `4ac56577f223952636160071ffa99bb7e17be89d1295b11ec44cc6a23ecba99f` 与 A 的下载原件一致。最后下载到一张 2048×2048 独立头像替身。 [第二张确认卡](avatar/02-before-start-2.png) · [引用和提交](avatar/evidence.json) · [合成头像画布](avatar/04-synthetic-avatar.png)

该次样本覆盖阶段二的一张头像。共享自检回执以整轮统计，显示 `expected=1`、`generated=4`、`placed=4`，三个方向板也在其中。引用绑定、阶段二价格、批准和输出数量由浏览器与本机供应商各自的记录验证。其余平台资产、真实供应商模型质量与花费、生产 LLM 是否自发遵守技能说明仍待验收。Lovart 冻结方向未选，后续头像为独立本机模拟。 [回执](avatar/evidence.json)

## 重放

使用有仓库测试依赖、Playwright、Chromium 和 C 编译器的环境。脚本验证精确提交并限制测试网络到本机。默认重放冻结停点，追加 `avatar` 参数运行独立继续轨迹。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./reproduce.sh /path/to/ComfyArt /path/to/new-results
```

[机器摘要](SUMMARY.json) · [图片原件摘要](LOVART-ORIGINALS.json) · [校验清单](SHA256SUMS)
