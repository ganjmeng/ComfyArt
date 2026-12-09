# #1247 外部技能 · Loomi 真画板双尺寸预览

精确候选 `940e6df2e7a69820cd85f102ce93c4de076650bd`、tree `abcf72a5a319234b97490f47edd2c2960aaba8ff`、dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。复用真实 Lovart 历史 A/A 无字底图和原生三层可编辑文案，检查 2560 × 1440 画板中的 1546 × 423 矩形，原点为 (507,508)。画板仍是既有参考预览，实际右方终稿与 YouTube 发布裁切待验。[原画板证据](https://github.com/ganjmeng/ComfyArt/tree/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32)

| 检查 | 结果 |
| --- | --- |
| 正常技能 ZIP 导入、选用和 Composer 提交 | Chromium 真走两轮，提交均成功 |
| 脚本回环的真实画布和工具 | 1 次技能读取、1 次画板几何、2 次裁切，场景与交付标记无修改 |
| 脚本回环的模型请求 | 先收到 320 × 88 JPEG，最终请求同时带 320 × 88 与 390 × 107，PNG 与既有公开裁片逐字节相同 |
| WaveSpeed 真模型 | 首次文本请求即 HTTP 400，未执行任何技能或裁剪工具，未发送图片 |
| 账务 | 真模型 1 次语言 POST，供应商未返回用量或金额。图片供应商报价、上传、任务均为 0 |

WaveSpeed 认证目录列有 `openai/gpt-4.1-mini`，标出 `tools`、`tool_choice`、`temperature`、`max_tokens` 和 32,768 输出上限。模型上游文档列出图像输入与函数调用。供应商答复只有 `upstream_error / bad_response` 和 “Request failed. Please check your input parameters and try again.”。精确候选的回环包络审计确认首次请求的四个可选字段都列于目录中，使用 56 个函数工具和 32,768 输出上限。未找到明确修正点。视觉模型实际接收两种尺寸及根据图像推断笔触颜色和来自哪侧仍待验证。[真失败回执](live/review-receipt.json) · [原生回环回执](loopback/review-receipt.json) · [上游模型文档](https://developers.openai.com/api/docs/models/gpt-4.1-mini)

WaveSpeed 真模型失败截图

![正常 Composer 提交后显示 HTTP 400](live/native-first-request-error.png)

脚本回环截图。画布和工具为真实实现。聊天里的颜色判断来自测试脚本。两图右上的余额为本机媒体桩的固定值。

![脚本回环展示同一真实画板和工具](loopback/native-scripted-inspection.png)

## 复跑

准备精确检出、仓库测试依赖、系统 Chromium、Playwright、Pillow、pytest、C 编译器及 #911 已核验的原图归档。脚本只在本机导入完整原图作为画布底图，外部通道按摘要只允许下列两张公开裁片的 JPEG 转码和合成测试文字。回环模式不读供应商绑定。

```bash
mkdir -p fixture/control/exact-01
for width in 320 390; do
  curl -q -fsS "https://raw.githubusercontent.com/ganjmeng/ComfyArt/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/mcp-crop-${width}.png" \
    -o "fixture/control/exact-01/mcp-crop-${width}.png"
done
YTBANNER_NATIVE_FIXTURE="$PWD/fixture/control" YTBANNER_SHARED_FIXTURE="$PWD/fixture/shared" \
  YTBANNER_OFFLINE=1 bash fixture/run.sh /path/to/ComfyArt /path/to/new-evidence /path/to/verified-archive
```

需要验证真实模型时，以已授权的本机供应商绑定作为第四个位置参数，并去掉 `YTBANNER_OFFLINE=1`。捕获响应后运行 `python fixture/summarize.py /path/to/new-evidence`。输出分别保留真实与脚本结果，缺少供应商用量时金额字段保留 `null`。
