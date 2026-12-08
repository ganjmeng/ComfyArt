# #1216 矩形局部重绘备用模型的独立回放

对 `25c23987d68ad05931db4abc69839de7faf452e0` 的生产浏览器包进行 Chromium 三分支回放。树为 `d027cd4cd5600db9660d12a72270e5af93f0b574`，dist 为 `59c838c41caff245fa4fcaefdf75d43fe53c0c92`。原生工具栏上传带 `OFFLINE TRANSPORT FIXTURE` 标志的合成棋盘 PNG，选为已发送聊天中的画布图像。真实 UI、Agent 工具链、浏览器 HTTP、服务端裁片和贴回逻辑均参与运行。LLM 与供应商使用本机可控替身，外部请求与实际费用均为 0。结果只用于验证流程和像素边界。

![Sunburst 失败后，原生 Flare 编辑二次报价为 17 积分](01-flare-approval.jpg)

![备用裁片结果由服务端贴回 768×544 的原生画布](02-native-pasteback.jpg)

![备用精确报价变为 25 积分，原生画布提示重新报价](03-reprice-refusal.jpg)

![确认后本机源图被替换，原生画布提示重新报价](04-changed-source-refusal.jpg)

初次 Sunburst 运行使用旧浏览器蒙版和贴回框。第一次 Start 返回 202，WaveSpeed 测试任务返回 model-offline。切换后 Flare edit 单独报价，确认前备用上传和提交均为 0。浏览器备用请求包含图像引用、矩形、提示词、型号、确认状态和功能，内部凭据只在回执中记录为布尔值，浏览器备用蒙版上传为 0。服务端按已提交的原图字节封存生成 384×384 RGB 裁片，位置 `(160,58)`，裁片矩形半开区间 `[160,58,544,442]`。用户指定的编辑矩形 `(280,190,144,120)` 位于其中。原价时供应商只收到一个裁片，最终精确报价和一次实际提交的 JSON 完全相同。

| 分支 | 备用本机供应商上传 | 备用任务 | 终态 |
| --- | ---: | ---: | --- |
| 原价 17 积分 | 1 个裁片 | 1 | Done，局部贴回 |
| 确认后精确价 25 积分 | 1 个已确认裁片 | 0 | 提示重新报价 |
| 确认后源文件变化 | 0 | 0 | 字节封存核对失败，提示重新报价 |

完整贴回 PNG 为 768×544，SHA-256 `75d879fb8a7b7d0e4ad9532dd5d5f408b998ff805f3d14cd94cd921f29126d22`。变化 40,690 像素，半开边界 `[241,151,463,349]`，裁片外变化 0。独立按 Pillow GaussianBlur 重算的 RGB 最大通道差为 0，中心 `[30,240,150]`，边缘探针 `(274,250)` 为 `[31,136,124]`。

完成截图中，旧 Sunburst 失败提示短时可见；聊天缩略图目前排在首个图像工具行下方，后方另有 Flare 行。请求、已确认型号和文件字节均有独立校验。该归属问题位于共享的聊天结果渲染 `src/ui/ChatMessage.tsx` 的 `outputsOf` 与 `genAt` 插入逻辑。

## 复跑

在 Linux 准备包含上述提交的 ComfyArt Git 检出、仓库测试依赖、Chromium 和 C 编译器。`run-proof.sh` 展开精确 Git 树，使用 `/dev/shm` 的隔离项目和测试用户，回放完成后仅保留测试回执和截图。可按本机环境指定 `MASK_QA_PYTHON`、`MASK_QA_PYTHONPATH` 与 `MASK_QA_CHROMIUM`。

```bash
MASK_QA_PYTHON=/path/to/test-venv/bin/python \
MASK_QA_PYTHONPATH=/path/to/test-dependencies \
bash run-proof.sh /path/to/ComfyArt 25c23987d68ad05931db4abc69839de7faf452e0 /path/to/new-review-output
```

`browser.xml` 是精确通过回执，三个 JSON 留下上传、报价、结果及像素审计。归档移除了本机动态端口、画布形状 ID、临时文件名、运行主机名。`sha256sum -c SHA256SUMS` 校验本包。
