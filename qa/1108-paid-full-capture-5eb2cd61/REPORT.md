# #31 先拍全身原片，再裁七分身

同一张冻结原照，普通 Agent 里经一次原生确认，生成一张全身棚拍，再本地裁为七分身。隔离配置把编辑默认固定为前两次使用的 Sunburst，并关闭编辑 Auto 分类改派，以保留同一模型。这是共享图像流程的受控构图对照。候选产品代码为原 #1188 的 5eb2cd61。 [输入与历史真图](../1108-paid-single-three-quarter/REPORT.md) · [候选](https://github.com/ganjmeng/ComfyArt/pull/1188)

| Lovart 冻结七分身 | ComfyArt 本轮实付全身原片 | ComfyArt 无放大七分身裁片 |
| --- | --- | --- |
| ![Lovart 人像七分身](../../911/lovart-ai/portrait-studio/result-02.png) | ![WaveSpeed 实付全身](full-capture-original.png) | ![全身原片裁出的七分身](three-quarter-crop.png) |

两位独立审阅都通过本裁片的定性取景。双腿分开，膝下到接近小腿中段，脚踝与鞋留在画外，头顶约 4% 留白，双肩、衣饰和左肩包带与同侧花纹包都可见。宽松裤料遮住膝骨，膝位目估约在画面高度 79%–83%，82% 上限无法精确核验。相比 Lovart 的交腿、插袋和方向性棚光，本轮站姿更正、更对称，棚光更均匀。此范围限本裁片，完整技能仍待正式验收。

| 记录 | 实测 |
| --- | --- |
| 原生报价和 Start | 1 行、1 张、一次明确确认，US$0.1755 |
| WaveSpeed | 任务 43281233984b4f5d92f620836e2ffd80；发送 3:4/4k，默认 medium |
| 画布终态 | Done，自检目标 1、生成 1、落板 1、缺失 0，画布 HTTP 下载与供应商 PNG SHA-256 相同 |
| 原片 | 实际 2480×3312，SHA-256 5b4591a6d9eb72e5a1fec5532f8c003ac3ccdf7f7a524a48e4b488c4b31dac38 |
| 裁片 | 原片像素框 (226,0,2254,2704)，2028×2704，精确 3:4，无缩放，无第二次生成 |
| 账务 | WaveSpeed US$9.80184 → US$9.62634，实扣 US$0.1755。本轮及之前的 4K 预检共 33 次带 usage 的 DeepSeek 请求，按运行费率估算 US$0.018968268 |

![真实全身原片落板后的 Done](native-canvas-done.png)

浏览器回测完成了实际落板和闭合，最后在测试自设的 3800px 长边下限失败。供应商收到 4k 档位，原片实际长边为 3312px。回执及浏览器失败报告均保留。价格和模型路由预检分别出现过报价档位和运行模型不一致，相关测试在供应商生成前拦住。 [实付回执](receipt.json) · [Chromium 原始终态](evidence.json) · [尺寸断言](browser.xml) · [预检](../1108-full-capture-4k-preflight/README.md)

执行 python crop_capture.py full-capture-original.png new-crop.png 复现同像素裁片。原片与裁片的 SHA-256、画布原件等同性和相关约束纳入 46 项固定回测。 [裁切脚本](crop_capture.py) · [独立运行记录](provider-requests.jsonl)
