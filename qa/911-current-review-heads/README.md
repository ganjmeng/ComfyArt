# #911 · 正式头签收与集成证据

本次按 GitHub 正式 head 核对 18 条相关 PR。4 条 Ready、14 条 Draft。每条标准 `test` job 通过。GitHub 正式 Review 提交数为零，已读讨论未见这些精确头齐备 Product、Design 和 QA 的签收，历史签收仍限各自的旧提交。主干为 `9db927553255a86a232e4efd698da977db7cac9e`。 [角色规则](https://github.com/ganjmeng/ComfyArt/issues/78) · [现行 EL 合并口径](https://github.com/ganjmeng/ComfyArt/issues/78#issuecomment-6856918869) · [截图口径](https://github.com/ganjmeng/ComfyArt/issues/78#issuecomment-6703147780)

| PR | 精确头 | 状态 | 标准 CI | 评审范围与依赖 |
| --- | --- | --- | --- | --- |
| [#1098](https://github.com/ganjmeng/ComfyArt/pull/1098) | `0a7d73dc` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48025930684/job/147338449140) | 正式单补丁通过。混合引用集成和真实双图另待 |
| [#1126](https://github.com/ganjmeng/ComfyArt/pull/1126) | `29acb96b` | Ready | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47962893912/job/147129502802) | Pulse 技能主体，#1218 的实际基分支 |
| [#1160](https://github.com/ganjmeng/ComfyArt/pull/1160) | `88f3a149` | Ready | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47573388369/job/145841128074) | 新图批次和重试的 Start 守卫 |
| [#1162](https://github.com/ganjmeng/ComfyArt/pull/1162) | `734998cf` | Ready | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47566120356/job/145818141571) | 问询卡可见字形测量 |
| [#1164](https://github.com/ganjmeng/ComfyArt/pull/1164) | `e37b7e09` | Ready | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47568230673/job/145824811021) | 离线媒体和 SVG 测试 |
| [#1178](https://github.com/ganjmeng/ComfyArt/pull/1178) | `1d542a87` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48009865475/job/147284902195) | 白底及框线选模回归 |
| [#1184](https://github.com/ganjmeng/ComfyArt/pull/1184) | `abaf51b3` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47668225482/job/146141023892) | 迟到的请求绑定原运行 |
| [#1196](https://github.com/ganjmeng/ComfyArt/pull/1196) | `22078216` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47980736068/job/147189144906) | 项目参考入口，#1217 的实际基分支 |
| [#1202](https://github.com/ganjmeng/ComfyArt/pull/1202) | `873c6342` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47774642682/job/146478895427) | 旧版 PNG/JPG 路线，和 #1212 同一需求 |
| [#1207](https://github.com/ganjmeng/ComfyArt/pull/1207) | `3a62f271` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47824158758/job/146646017790) | 续租。停止边界依赖 #1184 |
| [#1212](https://github.com/ganjmeng/ComfyArt/pull/1212) | `ac1b75cc` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48013836569/job/147297963994) | PNG/JPG/PDF 同倍率，待确定与 #1202 的路线 |
| [#1216](https://github.com/ganjmeng/ComfyArt/pull/1216) | `29f8d434` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47976765531/job/147175938849) | 显式确认。组合使用适配后的提交 |
| [#1217](https://github.com/ganjmeng/ComfyArt/pull/1217) | `8d0b0a0f` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47993082529/job/147229760678) | 关联画框引用去重，叠在 #1196 |
| [#1218](https://github.com/ganjmeng/ComfyArt/pull/1218) | `a85b592e` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48004472074/job/147267257895) | 模板入口。叠在 #1126，真实 Pulse 动效待答 |
| [#1220](https://github.com/ganjmeng/ComfyArt/pull/1220) | `bacdfb86` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48007260187/job/147276368605) | 触控适应选中 |
| [#1221](https://github.com/ganjmeng/ComfyArt/pull/1221) | `a2e613e1` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48008022334/job/147278850999) | 画布涨价重新确认 |
| [#1223](https://github.com/ganjmeng/ComfyArt/pull/1223) | `61fbbe9e` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48011340409/job/147289746931) | 按阶段约束 Meta 画幅。真右侧终稿待 |
| [#1225](https://github.com/ganjmeng/ComfyArt/pull/1225) | `188c44db` | Draft | [通过](https://github.com/ganjmeng/ComfyArt/actions/runs/48029756249/job/147351430990) | 显式同窗锚点两路通过。字面 href 选择器边界仍待 |

## 集成证据

- #870 的三项支持修复有各自精确头。EL 在签收后复验实际合入的源码树与 dist。Reference 链路从 #1196 再到 #1217，两条精确头分别留有裸主干 17 条旧失败，对照 Gate 在相同 dist 上退出 0。 [主干卡与校准](https://github.com/ganjmeng/ComfyArt/issues/870) · [Reference 对照](https://github.com/ganjmeng/ComfyArt/actions/runs/47992778838)
- #1184 的运行绑定先于依赖它的 #1207。已验证 #1216 与它们在合成树 `6d5565ef` 中协作。Reference 接入的 `d90f0c18` 也有完整结果。 [Stop、续租与确认](https://github.com/ganjmeng/ComfyArt/actions/runs/47995823478) · [加入 Reference](https://github.com/ganjmeng/ComfyArt/actions/runs/47998493931)
- #1098 正式头 `0a7d73dc` 更新一条旧测试摘要，生产代码和 dist 与 `96f4db4` 一致。带共享 Reference、确认和运行防护的 `be44c45a` 有独立完整 Gate。技术评审需要分别确认两个确切范围。Lovart 停在 264 积分报价，右侧已实付的旧成片仅单视频，真实双图交付待验。 [正式单补丁复现](m21-pin/README.md) · [完整集成官方 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48022008235/job/147325145944)
- #1218 钉在 #1126 分支上，后者的实际基提交为 `29acb96b`。完整同 dist 组合验证共享报价和 Reference 的相容性，旧模板可原生播放。 [组合 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48014665118)
- #1202 与 #1212 继续分别保留。#1212 的同一倍率路径覆盖 PDF 嵌图几何，并有 PNG、JPG、PDF 原生证据。 [原生反例和修正](https://github.com/ganjmeng/ComfyArt/pull/1212)

[精确头与标准任务回执](review-heads.json)
