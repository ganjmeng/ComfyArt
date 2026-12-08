# #29 实付方向 C 的下缘与可调整范围

![真实付费方向板底部与留白测量](paid-board-c-layout-envelope.jpg)

右侧 2560×1440 原件的 B/C 浅色分隔是第 969–992 行。完整保留 A/B 像素时，原尺寸 C 区最多上移 24 原图像素。折合 2048 px 审图宽度是 19.2 px，下缘目标为 28 px。按照 600 px 视图折合 5.625 px。

要获得 28 px 留白，保留分隔带时 C 需等比缩小 7.83%，移用完整分隔带时仍需缩小 2.46%。三条蓝色分隔线延伸至右侧 PNG 最末行。原件中 C 的网格底边仍不完整，排版只能调整可见区域。Lovart 同阶段原件下沿无高色差像素的连续行数为 38，ComfyArt 为 0。右侧方向未选，阶段继续 HOLD。本轮供应商实扣 US$0。 [量值与两张原件的 SHA](layout-receipt.json)

复算需要 Pillow、NumPy 与 Noto Sans CJK。结果图和回执两次重建同字节。以下目录使用原始归档的相对路径，脚本会校验两份源图的 SHA-256。

```bash
python3 -B measure_geometry.py /path/to/frozen-archive > /tmp/c-layout.json
python3 -B render_geometry.py /path/to/frozen-archive /tmp/c-layout.json /tmp/c-layout.jpg
```
