# #1282 外部 ZIP 视觉回放

Refs #911 #1226 #1247 #1249

外部 ZIP 导入 Composer 后，模型可以用同一批 view_canvas 调用检查画板指定区域的两种手机尺寸。按画板 1× 坐标裁剪后缩放，按区域和尺寸去重。发送时先回齐工具结果，再附图，保留原始历史。限定单个正向画板、整数边界和像素预算。

|320 px|390 px|
|---|---|
|![320](https://raw.githubusercontent.com/ganjmeng/ComfyArt/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-320.png)|![390](https://raw.githubusercontent.com/ganjmeng/ComfyArt/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-390.png)|

主干 570cae9c 回放裁片哈希不符。82c09465 构建、69 项定向测试、离线回放通过，两张 PNG 与公开基准逐字节相同。真实 GPT-4.1-mini 经生产工具链读取两幅预览，识别出右侧蓝色笔触和橙色点缀。3 次请求均 HTTP 200，约 US$0.0163。回复超出每尺寸一行的要求，额外提到的红色未计分。未生成新图，未评判整套 Skill 的审美。

仅移植旧栈的裁片与工具顺序修复。当前主干 54 个工具已通过真实调用，未引入旧版 schema 转换。

![实测](native-imported-skill-inspection.png)

## 复测
按 pins.json 检出源码，在 Chromium 测试环境运行 pytest -q tests/test_bot_local_llm.py tests/test_view_canvas_dedup_and_refs_1051.py tests/test_skill_artboard_crop_e2e_911.py tests/test_review_toggle_364.py 。日常回归无需付费。
按 #1249 的原画板夹具导入外部 ZIP，将工具数量断言从 56 更新至 54。简报提供了画板坐标和两种尺寸，未提供答案，未验证自主选择区域。核对 PNG 与上方公开基准，再检查同批两条工具结果均在两张图片之前。未发送整幅画板。
