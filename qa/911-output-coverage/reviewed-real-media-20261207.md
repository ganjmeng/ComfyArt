# #911 真实输出被审阅的覆盖下界

本次复核保持 49 项原榜单和历史签收范围。46 个冻结用例均通过本机回执字段与媒体 SHA 核验，另 3 项已核对身份和历史资料，仍缺同范围 Lovart 真品。历史至少 25 项曾在限定范围通过付费审图，其中至少 22 项有签收且合入。以上数字保留首屏、锚点和静帧等原有范围。 [冻结覆盖台账](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/911-output-coverage/coverage.json) · [可回测用例](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/911-visual-cases/CASES.json)

此外，十四个不同条目有真实 ComfyArt 输出被审阅，包含部分达标和保留未达标。合计至少 39 个条目有真实审图记录。全技能同范围 Lovart 对照和正式验收另按逐项回执判断。

| 技能排名 | 审图范围 | 冻结证据 |
| --- | --- | --- |
| 1 | 四张真实媒体，脚本工具链的产品复核为 HOLD | [实付原件](https://github.com/ganjmeng/ComfyArt/blob/73918e6f1e60390c7e7e10a78887c9ed12c2bca8/911/wavespeed/20261117-0f0e9328-scripted-failure/README.md) |
| 21 | KIGU 两张真实 After。Flare 1920²，Seedream 2048² JPEG，后者构图与壁挂笔筒暂缓 | [Flare 原件](../1092-kigu-after-official-649c5773/README.md) · [Seedream 原件和逐字节回放](../1092-kigu-after-seedream-649c5773/README.md) |
| 22 | KIGU 同源两张真实输出，尺寸通过，部分视觉细节待验 | [首轮和补图](https://github.com/ganjmeng/ComfyArt/blob/7705fde167cd24b344d0790c9aa794379d5ac6dc/qa/1094-kigu-exact-qwen-29950838/README.md) |
| 23 | 晨屿咖啡两张实付方向板。补测图文通过方向比较，瓶标已去多余印墨，纸面接缝暂缓 | [修正版与回执](../1096-morning-isle-paid-structured-a2f90b66/README.md) · [原生瓶标修补](../1096-morning-isle-label-inpaint-a2f90b66/README.md) [A/B/C 真重绘与零费回测，A 接缝暂缓](../1096-morning-isle-abc-visible-ink-a2f90b66/README.md) |
| 25 | 野白电台两轮六张实付方向板，补测人物和文案通过，B/C 色板待补 | [补测原图与回测](../1100-yebai-grounded-b0d10906/README.md) · [首轮反例](../1100-yebai-paid-b0d10906/README.md) [B/C 原生可编辑色板原型](../1100-yebai-editable-palettes-b0d10906/README.md) |
| 26 | SONA 锚点与三个静态分区，补画规格板后双审通过，正式签收待 | [最新成套对照和原件](../1109-sona-specification-repair-b53bd57/README.md) [d56d766a 正式回归与 17 条基线失败](../1109-narrow-final-source-b6a293ae/confirm-assertion-followup/1109-exact-47842022851.json) |
| 30 | 四张包装图双审，瓶标改进，盒面容量等仍有差距 | [实付与设计复核](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1106-real-packaging-58d82ac9/REPORT.md) |
| 31 | 三张人像双审，最宽景别及配饰留下缺项 | [实付与逐图复核](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1108-real-portraits-3cecf086/REPORT.md) |
| 33 | KuroBrew 锚点、四张真实续图与刀盘单图补拍 | [左右素材](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1149-kurobrew-four-paid-74cbd378/README.md) · [刀盘补拍](../1149-kurobrew-burr-fcee11d6/README.md) |
| 35 | 同源成套与单张补拍，第三镜头步态和裁切仍有差距 | [补拍盲审](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1117-pose-fission-viewpoint-2bbc0043/README.md) |
| 42 | 真横版内部独审，左侧横版止于 Code ready | [审图与精确交付](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/pr1134-e493c118-live/REPORT.md) |
| 43 | CRT 真图双审，原始选区和视觉边缘有差距 | [同图审阅](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1136-crt-paid-e2bfeb6/REPORT.md) |
| 45 | 动态海报真实静帧与短片，移动端回放 | [短片](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/REPORT.md) · [移动端](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1138-mobile-original-playback/REPORT.md) |
| 46 | 实付双图有两位独立审阅，正式签收待 | [两张原件](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1193-photo-split-paid-9cf4b30f/REPORT.md) |
