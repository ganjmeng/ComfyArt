# SONA Mini 2 · 同源首屏照片顶边补光

基于同源首屏已审过投影尾端的 A 版，用一层原生冷灰线性渐变减轻照片上缘的亮度跳变。共享 `add_gradient_shape` 使用 90°、颜色 `#B5BABF`，不透明度从顶端 60% 降到 0%。补光范围 `[616,134,1252,212)`，照片的直角边界可见。[工具与原生导出回执](receipt.json)

![同阶段 Lovart 与 ComfyArt A、B，在 390px 同几何观察](same-stage-390-comparison.jpg)

| 同阶段首屏 | 原生跨顶亮度跳变 p90 | 390px 跨顶 p90 |
| --- | ---: | ---: |
| ComfyArt A，已验收尾影 | 113.639 | 97.575 |
| ComfyArt B，新增上缘补光 | 78.136 | 66.122 |
| Lovart 冻结首屏 | 86.924 | 59.195 |

亮度采用 8 位 RGB 的 Y′，共同横向采样为 730≤x<1130。原生跨顶取照片起始行与上一行。390px 是同一桌面画板按相同方法缩放的预览，在照片顶边附近取相邻行最大跳变。补光结束边新增跳变 p99 为 0。整行新增差中位数的 p99 为 1.665。初次逐像素新增差 p99 为 3.213，原生后续复验保留该读数，并以整行统计核对可见横缝。实际区域内纵向亮度跳变 p99 从 6.928 降至 2.928。 [测量方法与值](edge-measurements.json) · [原生边缘细节](native-top-strip-comparison.jpg)

48,592 个 RGBA 像素仅在 [616,134,1252,211) 变化，批准区之外、产品、文字区、两个 CTA、旧尾影和纸边的变化像素均为 0。原图资产和 17 个原生文字层保持一致。 [差异报告](pixel-difference.json) · [像素蒙版](pixel-diff-mask.png)

| 1280×720 1× PNG | SHA-256 |
| --- | --- |
| A 旧尾影版本 | 0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6 |
| B 新补光、冷重开后的工具栏导出 | de949f74f7759fdb1719ecd12a3cbbfd11ac1913b21854eaca86fb153e9c258d |
| 删除一层补光恢复 A | 0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6 |

[真实 B 成片](B-top-light-1x.png) · [B 原生画布](B-top-light-canvas.jpg) · [冷重开后原生导出](toolbar-png-1x.jpg)

独立在 1× 原图和 390px 等宽预览审阅顶边，直角边、商品亮面和接触投影保留，补光范围收尾无突兀横线。ComfyArt 顶部光线仍比 Lovart 更平直。本轮视觉通过只覆盖照片顶边，整体照明、留白和原件之外的自然衰减待验。 [独立量测与像素差](independent-review/top-light-evidence.json) · [独立量测脚本](independent-review/review_top_light.py)

## 本机复跑

使用精确 eeb38879、已归档的带 delivery-proof.json 的中性底稿、原始产品 PNG、已固定的 A 导出和 Lovart 冻结官方 PNG。夹具使用回环，模型和媒体费用均为零。

    bash replay.sh <ComfyArt 仓库> <中性底稿目录> <实付原始产品 PNG> <同源 A PNG> <Lovart 冻结 PNG> <新输出目录>

发布包的复跑通过 1/1，新导出 PNG 与首次成片逐字节一致。[复跑回执](independent-review/package-replay.xml)

Lovart 原生 PNG 留存在本机，复跑前按原件 SHA 校验；公开对照使用从该原件提取的缩览与局部。 [Lovart 原件校验值](source/lovart-pin.json)

[中性底稿与布局](https://github.com/ganjmeng/ComfyArt/tree/1c7918546ab1beec82b5070ed3dad47f2af781ee/qa/1226-sona-photo-inset/replay/neutral) · [同源实付产品原图](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-specification-repair-b53bd57/paid/supplier-anchor.png) · [A 原生底图](https://github.com/ganjmeng/ComfyArt/blob/780b15912ff452773762a3ba1f510a34162302ce/qa/1226-sona-local-native-shadow-49799824/native/exact-01/after-1x.png)
