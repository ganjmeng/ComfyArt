# 桐灯动效海报的小屏核验

Lovart 和 ComfyArt 两张真实静帧都正确保留「桐灯」与「一室暖光」。Lovart 的浅奶油色、柔雾、矮宽瓶和竖排深棕标题更轻盈。ComfyArt 的深琥珀、高瘦瓶、横排浅金字和玻璃高光形成更强的对比，符合这次确认的暖琥珀、无品牌蓝方案。Lovart 的归档范围是静帧，动态播放单独评价。 [两张真实静帧](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/left-lovart-right-comfyart.png)

Chromium 将归档的 834×1112、6.042 秒无声 MP4 按 390×520 CSS 像素完整放进 390×844 移动尺寸视窗。按实际帧回调观察到两次 6.000→0.000 秒回绕，手动跳转 0 次。边界回调间隔约 83 和 67 毫秒。首尾帧的 RGB 平均差为 1.35/255，低于片内相邻帧差的第 95 百分位 1.72/255。标题清楚，副题完整可读，笔画偏细，尤其「一」；缩略展示时需重新判断可读性。此处覆盖移动尺寸浏览器，具体社交平台的裁切和覆盖层另有规格。 [播放回执](mobile-receipt.json) · [帧统计](frame-metrics.json)

| 循环中 | 第二次回绕后 |
| --- | --- |
| ![移动尺寸播放约三秒时的真片](mobile-mid.png) | ![第二次回绕后的同一真片](mobile-after-second-wrap.png) |

沿用原 MP4，全部资源请求为本机回环，新增费用 US$0。给出原片路径和新输出目录即可复跑。 [供应商原片](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/video-recovery/motion-original.mp4)

```bash
python check_mobile.py /path/to/motion-original.mp4 /path/to/new-output
python measure_frames.py /path/to/motion-original.mp4
```
