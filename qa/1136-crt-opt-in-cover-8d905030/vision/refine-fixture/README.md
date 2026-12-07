# 基于首轮预测的原生画布局部定位回测

沿用视觉检查的原生选图、官方预算门和单次调用标记。使用相邻 coarse 目录的上一轮真实预测裁出带上下文的图块。实际冻结坐标只用于把回包映射回整图后评分。运行时以 CRT_VISION_CHECKOUT、CRT_VISION_PYTHON 和 CRT_VISION_EXTRA_PYTHONPATH 指定锁定检出及 Python 环境。第三个参数为归档的目标尺寸 PNG。

本地预检使用 bash run.sh dry /path/to/new-output /path/to/canvas-delivered.png。经授权执行单次官方请求时使用同样参数，将模式设为 live，并设置 CRT_VISION_REFINE_LIVE=yes。
