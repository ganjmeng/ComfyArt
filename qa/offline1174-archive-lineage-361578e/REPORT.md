# #45 桐灯动态海报一次确认回放

PR #1174 的 `361578e3277800a08764a503c5bf30c144061d10`，源码树 `4bca0d28ad778f18a93ea5ae9447fa72373c6c4b`，构建树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。原生 Chromium 输入历史的 103 字 brief 和归档问答，显示一张两行报价卡。一次点击「继续生成」返回 HTTP 202，交付一张静帧和一条同源首尾的 6 秒静音循环。两项测试通过，耗时 13.24 秒。 [候选提交](https://github.com/ganjmeng/ComfyArt/commit/361578e3277800a08764a503c5bf30c144061d10) · [测试日志](browser.log) · [结构化回执](native-package-evidence.json)

| 同一张两行报价卡 | 同一画布的静帧和 2 秒处视频 |
| --- | --- |
| ![一次确认两项交付](one-quote.png) | ![原生 Chromium 回放历史产物](browser-canvas.png) |

## 画布来源校验

生产流程先把供应商原图保存到磁盘，再把合规图片缩放并居中裁切到锁定尺寸。旧验收脚本在第一次写盘时把供应商原件的摘要登记成上板文件摘要，合法变换后误挡住了依赖动画的帧上传。调整限于验收脚本。脚本从归档在磁盘的原始 PNG 独立重算，用整数计算覆盖缩放尺寸，Lanczos 缩放后居中裁切，逐字节核对 PNG。通过真实 `wait_generation` 回执将文件绑定到画布形状与素材，随后核对同一文件、画布可下载字节、实际 multipart 内容和动画首尾上传链接。反例确认，给出供应商原件或指向其他文件的回执都会被拒绝。 [测试脚本](replay/test_archived_package.py) · [原验收脚本改动](replay/lineage.patch.gz)

| 媒体 | SHA-256 与尺寸 |
| --- | --- |
| 历史 WaveSpeed 原始 PNG | `994283b32545e44edf934cf989d0baf7e74bc5b8d3e5c60a06db7272a39da1e6`，1664×2224 |
| 独立重算、磁盘上板 PNG、真实画布读取与唯一一次上传 | `75b8555ade578f4fda2aa088cf9d530f201e50ec6acebfe0cb16d40a43ea881e`，缩放到 1536×2053 后裁成 1536×2048 |
| 历史 WaveSpeed MP4 与回放实际提供给画布的文件 | `64c19896216fbc9886b5fc6323f41827b13c7eb36be22faa9751c06ee2dad3d8`，834×1112（3:4）、6.041667 秒、无音轨。Chromium 确认原生视频播放、定位到 2 秒、循环开启 |

## 范围与费用

媒体来自已经归档的真实 WaveSpeed 静帧和原视频任务。历史上真实静帧和视频分别通过各自的审批生成，完成后复开视频使用原接受任务的 GET。本次从磁盘读取同一媒体字节，通过本机供应商替身创建两个新测试任务。真实应用执行正常审批、MCP、落板与依赖素材提交流程。脚本清空继承环境，浏览器和 Python 拦截外网，进程使用 loopback 网络限制。没有从历史签名链接请求媒体，也没有提交真实供应商任务或调用真实规划模型，新增外部费用为 US$0。 [历史静帧原件](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/still-original.png) · [历史视频原件](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/video-recovery/motion-original.mp4) · [历史只读复开证据](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/video-recovery/native-late-delivery.json)

本机替身收到一次静帧提交、一次合规首帧上传和一次动画提交。此次 `Usage` 返回两条供应商估价记录和两个金额相同的 agent 步骤记录，合计四行。当前证据仅覆盖一次确认的本机连续交付及来源校验。付费整包一次确认和账务去重仍待同提交验证。6 秒用于复现 Lovart 自填选项，#45 冻结的独立 4 秒用例继续保留。 [本机事件顺序](events.jsonl) · [独立 4 秒证据](https://github.com/ganjmeng/ComfyArt/blob/d0239054067b6e1642959095e42455dd66ba0249/qa/offline1174-terminal-refusal-361578e/REPORT.md)

## 复跑

将固定提交的干净检出放在 `replay/ComfyArt`，保留提交自带的 `dist`，在 Cloud 工作环境中指定当次原始归档目录和新输出目录。下面的命令只启动本地替身。 `replay.py` 也保留历史验收函数以便审计，复跑入口仅选 `test_archived_package.py`。

```bash
POSTER_ARCHIVE=/path/to/comfyart-1138-authorized-replay \
POSTER_QA_OUT=/path/to/new-loopback-output bash replay/run-archive.sh
```
