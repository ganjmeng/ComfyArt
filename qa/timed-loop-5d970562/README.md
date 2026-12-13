# #1283 桐灯定时循环

真实 DeepSeek 文字测试，媒体生成前停止。主干 d29e5253 与候选 5d970562 均从广场进入，54 工具，四题无预选。选择居中、光雾、瓶身高光、标题呼吸、3:4，自填 6 秒静音，要求静帧和短循环。旧版一次提出 generate_image 和缺 id 的 animate_image。候选先列出静帧及首尾帧视频，首次 quote_plan 仅列一张静帧。未执行报价。另两轮在记忆请求处被测试拦截，最终回放允许临时项目自行处理该工具。

独立对照使用同一模拟落图回执、相同静帧生成参数及各版本技能文字，开放七个工具，未经过连续 Composer。真实模型旧版选 animate_image，候选选 generate_video，duration=6、ratio=3:4，首尾帧均引用已给的同一个形状 ID，提示词含静音。每版一次，不推断稳定成功率。时长可能按模型支持范围取整，静音仍需检查实际音轨。未验证单次确认覆盖两步，#1138 保留。

![实际问答](ask.png)
![自填时长](choices.png)

## 复核
在 pins.json 版本运行 pytest -q tests/test_animated_poster_911.py tests/test_ask_multi_select_1027.py tests/test_994_ratio_audit.py 。12 项定向、类型检查、生产构建及 CI 通过。主干对照与修订版总计四轮 Composer 和两次独立文字调用，费用约 US$0.0741。截图中的金额是隔离环境显示值。下次可只运行本机测试。原始模型日志仅保留在项目工作区。
