# #990 姿势裂变请求验证

旧测试在 `118ebbec122132624c467a542ceea6b7496ac050` 上通过，即使第三个请求把所选人像替换成了本机上传的同尺寸测试 PNG。mock 实际收到这条不同的参考图 URL，四张结果仍都放入画布。[旧测试请求](baseline-wrong-third-zh.json) · [旧测试日志](baseline.log)

测试修订提交为 `7630565976baa52c68f38947aa7d24e757430611`。测试按每条实际模型 POST 的参考图 URL 查回上传字节，与用户选中的样图逐一核对。中文与英文 Chromium 正例均通过。反例保持模型、尺寸、提示词和四张实际落图，只更换第三张的参考图。修订后的测试明确指出第三张用了错误参考。[中文正例](candidate-selected-portrait-zh.json) · [英文正例](candidate-selected-portrait-en.json) · [第三张反例](candidate-wrong-third-zh.json) · [正例日志](candidate-positive.log) · [反例日志](candidate-negative.log)

截图来自真正渲染的问询卡。提交顺序与参考图由实际 HTTP 记录和上传文件的 SHA-256 验证。[中文问询卡](candidate-zh-question.png) · [英文问询卡](candidate-en-question.png)

安装现有测试依赖后，在对应工作树根目录运行 `GATE=1 python /path/to/publish/pose_probe.py --baseline --substitute` 复现旧假阳性，运行 `GATE=1 python /path/to/publish/pose_probe.py` 验证修订正例，再运行 `GATE=1 python /path/to/publish/pose_probe.py --substitute` 验证修订反例。反例应报告第三张参考错误并返回退出码 1。
