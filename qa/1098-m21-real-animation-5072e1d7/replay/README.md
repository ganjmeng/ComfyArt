# #1098 · M21 真实成片原生回放

这个用例验证 #911 第 24 项的已归档成片。Chromium 走正常的 ComfyArt 技能、参考视频、报价确认、生成回执、等待及原生画布交付。测试脚本固定 Agent 的工具调用，本地供应商按归档原件回放。它调用真实的产品代码，生成、报价及媒体端点均位于本机回环地址，测试费用为 US$0。

## 输入与运行结果

两个视频文件由操作者提供。运行器按 `CASE.json` 校验文件大小、SHA-256、候选的 Git HEAD、Git 整树及已提交的 Dist 树。

| 文件 | SHA-256 | 字节数 |
| --- | --- | --- |
| 冻结源片 `M21.mp4` | `cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb` | 2,868,607 |
| 已归档 WaveSpeed 成片 `supplier-original.mp4` | `0cecad0b96775a2c605ff0bdcbbdec906a2c5a4a175ddf77bc52e3ef03aa6a61` | 5,381,136 |

冻结源片来自 #1097 的同一参考输入。成片来自任务 `4512a0f3eade49648dbb3f5af9be1618`。提交档为 Wan 3.0、720p、1:1、5 秒、原生静音开关开启。实际归档文件为 H.264、960×960、30 fps、准确 5 秒、零音轨。 [M21 冻结源片](https://github.com/ganjmeng/ComfyArt/blob/2b1bb4f87936cbb2668492bdd020043cc9467909/qa/97-real-skills/M21.mp4) · [技能验收](https://github.com/ganjmeng/ComfyArt/issues/1097) · [实现候选](https://github.com/ganjmeng/ComfyArt/pull/1098)

## 重放方法

在 Linux 使用具有项目测试依赖的 Python 3.12、Playwright 对应的 Chromium、`ffprobe`、`cc` 和 Git。使用名称为 `ComfyArt` 的干净工作树，并准备候选已经提交的 `dist/index.html`。`CASE.json` 支持真实运行时的 `5072e1d7` 和只更新 Gate SHA 锁的 `c69199cc`。源文件保留名称 `M21.mp4`。

```sh
POSTER_PYTHON=/path/to/test-env/bin/python \
POSTER_CHROMIUM=/path/to/chromium \
./replay.sh /path/to/ComfyArt /path/to/M21.mp4 /path/to/supplier-original.mp4 /path/to/new-result
```

可用 `POSTER_EXTRA_PYTHONPATH` 指向已有测试依赖路径。运行器为测试子进程清空继承环境，设立临时 `HOME`，启用项目的网络 Gate，加载仅允许 IPv4/IPv6 回环的套接字限制，并限制 Playwright 页面请求到本机。它在指定的新输出目录写入 `evidence.json`、`browser.xml`、`browser.log`、画布读取的 `native-canvas-output.mp4` 和 `native-video-playback.png`。

## 等待回执和通过条件

`delivery_receipts.py` 的验证器复用于固定测试向量和完整 Chromium 用例。合法顺序是一条绑定指定任务与单一 holder 的开始回执，随后是任意数量的 `running` 回执，最后是一条 `done` 回执。每条等待都绑定该 holder。`running` 回执无交付结果，最终只放置一个成功的视频形状和一个媒体 URL。固定测试覆盖零次等待、重复等待、换 holder、重复结束和遗漏交付的情况。

完整浏览器用例使用真实的 Agent 等待循环，等待片段的测试时长设为 1 秒。本地供应商观察到至少两条 `running` 回执后才放出归档视频，因此持续等待的正例可复现。测试还核对确认前零上传和零供应商询价、确认后同一请求体按上传、询价、提交的顺序执行一次、M21 的画布与上传字节、已交付文件的 SHA-256 和真实 Chromium 播放状态。正式运行中的长等待与归档原件为该用例提供依据，重放回执和截图按离线证据标注。

## 已验证回放

正式候选 `c69199cc` 和真实运行头 `5072e1d7` 均通过 15 项测试。两次完整浏览器回放均观察到三次 `running` 和一次 `done`，获取到与归档成片 SHA-256 完全相同的文件。源片单字节篡改测试在创建输出目录与启动浏览器之前被拒绝。 [正式候选回执](evidence/formal/evidence.json) · [正式候选 JUnit](evidence/formal/browser.xml) · [真实运行头回执](evidence/paid-runtime/evidence.json)

![归档的真实付费原件在离线 ComfyArt 画布播放](evidence/formal/native-video-playback.png)
