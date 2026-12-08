# #29 YouTube 三方向板 C 案的下边界

同案简报是 Loomi Studio 的 YouTube 频道横幅。首轮 A/A/A 对应「先出三方向板」「保留全部三行」「纯图形」，没有参考图。这里用 Lovart 2048×1152 实付方向板和 ComfyArt 2560×1440 实付方向板，两者均严格为 16:9。ComfyArt 真图及画布下载的 SHA 均为 d8854004…，此前实际任务一项，实付 US$0.09。方向卡仍未选。 [冻结问答与 Lovart 原件](https://github.com/ganjmeng/ComfyArt/tree/04e9e6832f2c2d4a3e1f461443aa9dfb1bfdca21/911/lovart-ai/youtube-channel-banner) · [右板原件、实付和当前 HOLD](../1110-youtube-paid-board-1d06dd0c/README.md)

![两张实际付费方向板的 C 区与各自底边。最下方是最后 56 个源像素行的独立预览条。](c-lower-edge-comparison.jpg)

C 案文案仍可见。Lovart 底部最后 28 行没有满足同一高色差阈值的像素。右板最下一行有 1,706 / 2,560 个像素满足阈值，约 **66.64%**；最后 28 行合计 **68.71%**。右板最下行在 x 454–946 仍有连贯蓝色笔触，在 x 2360–2446 与 x 2447–2513 仍有蓝色叶形等内容。区间右端不含。图中红线紧贴源图下沿，右侧多处绘制内容与边缘相接，C 的网格闭合和底边留白保持 **HOLD**。

高色差指标采用 `max(R,G,B)-min(R,G,B)>44` 且 `min(R,G,B)<205`。读数描述实际 PNG 边缘已有的色彩，无法推断被裁区域的内容。A 和 B 方向不属于该局部读数。上图缩览采用下三分之一，最末 56 行另取条带，未修改源图。 [结构化回执](boundary-receipt.json)

本次仅审查真实的**首阶段选向前方向板**。未运行 A/A，未补图，未提交供应商任务。历史回环中的取消底图与左侧无字底图排版各保留原范围。真实右侧无字底图、左侧带字终稿和频道实际发布裁切仍待验证。 [历史后续边界](../1110-real-board-next-stage-replay/README.md) · [Draft #1110](https://github.com/ganjmeng/ComfyArt/pull/1110)

## 复算

从固定 review-assets 工作树读取两份原件。脚本先校验 SHA、格式和物理像素，再生成同样的 JSON 和缩览。仅需系统 Python、NumPy、Pillow。

```bash
python3 -B measure_board.py /path/to/review-assets /path/to/local-output
```
