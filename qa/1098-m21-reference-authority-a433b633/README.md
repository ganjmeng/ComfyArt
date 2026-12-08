# M21 · Reference 与共享报价完整候选

完整代码候选 `a433b6333016c9e9daad06f662bffdf54adc6019`，Git tree `03da777db81407a314c0bcc7a71e48b966a5b44c`，前端 dist `ebcbd2d898ecb437fd5d91826faa9f9a849fffc4`。候选在 QA ref 上，#1098 的正式 Draft 与主干仍待角色签收。

原生交互准备一条原始视频和两张有序风格图。两张图保存在 Reference 区，画布原视频可见。最终确认绑定已送达参考的顺序和字节、明确美元报价及当前运行租约。确认前零上传。引用内容或美元报价被替换时拒绝提交，后续队列引用不会覆盖原卡。若已知实际供应商任务后等候超时，保留该任务 ID 以便核账和避免重复提交。

![候选的项目 Reference 与未遮挡的视频](native-prepared-references.png)

![候选原生三文件确认卡](native-mixed-quote.png)

![旧实付单源输出在候选画布实际播放](native-video-playback.png)

474 项定向后端测试和 15 项 Chromium 原生及回执断言通过。回放中收到三次原件上传、一次精确复价和一次本机供应商桩提交。播放使用历史付费单源任务 4512a0f3eade49648dbb3f5af9be1618 原件，960×960、30 fps、5 秒、无音轨，落板字节 SHA-256 为 0cecad0b96775a2c605ff0bdcbbdec906a2c5a4a175ddf77bc52e3ef03aa6a61。此次原生复验新增供应商生成和费用均为零。右侧真实两图加原视频成片、左侧 Lovart 264 积分待确认，视觉对标仍 HOLD。

[原生关键回执](evidence.json) · [原生 JUnit](browser.xml) · [回归 JUnit](integration-tmpfs.xml) · [输入和可复跑夹具](fixture/CASE.json) · [合并前失败证据](review/README.md) · [官方 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48018975207) · [Lovart 旧阶段](https://github.com/ganjmeng/ComfyArt/tree/b73420ddd4aa05595859414a20b0346153c9727c/911/anim-2d/lovart)
