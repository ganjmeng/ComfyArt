# #1138 桐灯 · 同一原片的离线循环试样

主干 fa98a6f5036c9ad34084352a2a6b3b76f0a240fb 与 #1279 候选的 Git tree 相同。原片来自 Seedance 2.0 真实任务。复用该文件，无新生成。原始简报、首尾输入与旧测量见 review-assets 的 384deb0e 下 qa/loop-c51ce242。

## 复测

以下脚本只用于本案授权素材。render.sh 针对单轨无声 24 fps 的 145 帧输入，取前 144 帧，首尾约半秒按余弦权重混入首帧，输出恰好 6 秒。移除尾部多出的一帧并重编码，未更改产品默认行为。需要 FFmpeg（含 libx264）、ffprobe、NumPy、Pillow。

    bash render.sh tong.mp4 loop.mp4
    python compare.py tong.mp4 loop.mp4
    python audit.py delivered.png loop.mp4

compare.py 按原片副题区域时间中位亮度低于 140 固定选出 620 个像素，两片共用。steps[0] 为回绕，其余为片内相邻帧亮度差。回绕 8.395 → 1.187，首尾各 14 个片内跳变的最大值 3.847 → 1.964。高质量输出约 7.2 MiB，原片约 1.74 MiB。暗部掩膜仅为笔画近似。亮度差不能代替观感验收，静止锚帧混合可能放慢边界附近雾气，不宜直接套用到运动主体或运镜视频。

两个版本分别在独立 Chromium 会话从画布文件入口导入静帧和视频，关闭并重启，核对资源，悬停播放两次自然回绕，点击视频后从浮动工具栏下载。original.json 和 smooth.json 含树、文件摘要和播放采样。验证现有资产下载，未经过剪辑器再渲染。原件和修样仅存本地。仍待完整 Composer 交付和 Lovart 同案视频。
