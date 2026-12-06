# #911 冻结视觉用例

[CASES.json](CASES.json) 记录原简报、确认答复、交付范围、Lovart 实际归档阶段及逐项审图条件。有可核对证据的条目还保留回执和原件指纹。

在 `review-assets` 工作树用 Python 3.11 或更新版本运行。

```sh
python qa/911-visual-cases/check_replays.py
python qa/911-visual-cases/check_replays.py taobao-product interior-architectural-visualization
```

脚本离线核对已归档回执和图片 SHA-256。北岸一号用已签收的付费原件校验账务与最终提交的收口尺寸。 桐灯核对静帧原件、上板 PNG、静音 MP4、费用和移动尺寸播放回执。 包装用例核对四张原件与两次批准，也验证拒绝外盒后只记录三张上板。 人像用例绑定同一上传的三张付费原件，并保留七分身裁切未达到要求的审图记录。浏览器复跑入口及准备步骤在对应条目的证据报告中。审图按每项冻结范围复核构图、材质、排版与成套一致性，效果通过仍以真实交付、产品与设计签收、账务及发布验收为准。
