# #1215 · 参考输入与真实规划回放

主干 3c9a6cba。音频无文字在旧发送逻辑下通过 /send 给测试 provider 的内容声称有附图，普通聊天与外部技能 ID 各复现一次。red.xml 为只加这两条回归及共享提示后的中间版本，发送逻辑保持主干。unit.xml 是最终提交。复跑 pytest -q tests/test_bot_send.py -k audio_only_turn。

真实模型部分沿用布艺拼贴零参考简报和手工桌面预设。用生产 system_prompt_for_turn、compose_provider_text、generate_image 工具定义，模拟已读技能，限定单工具，只取真实 DeepSeek 的拟调用参数，无图像字节、无工具执行、无媒体请求。carry 把之前冷开记录的素材 ID 放入上一轮附图文字，当前轮请求侧面视角。未验证真实 Composer 全循环、外部 ZIP 的内容加载或图片视觉识别。cases.json 保存八次回放的参数摘要，顺序为基线、首次提示、修订提示和最终提交。首次提示在 carry 返回 placeholder，已放弃。基线和最终各通过一对，本次不能估计错误率变化。旧版 #1215 专用测试适配器跳过了共享提示，不能证明生产路径同样复现。

本地记录 scratch/comfyart-grounding-dec13。用 python report.py 从已有记录离线重建回测报告，避免重复调用。qa.sh 会重新生成提交，需先另存原有 pins。report.png 是 Chromium 截取的报告，不代表设计成品。
