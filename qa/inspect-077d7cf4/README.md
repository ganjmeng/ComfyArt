# #1215 · 共享生成后评审

## 本地匿名盲评

两位独立 AI 评审各开空上下文，只看四张随机字母命名的原件，展示顺序相反。评审不知道目标、文件来源、先前测量或另一方结论。任务是标出书封边框（忽略散线和阴影）、读标签、检查道具并选手机缩略首选。Astra 6.3 与 Sol 6.2 均选择 V，认为居中标签清楚、色块边界清晰，均指出剪刀贴右侧。四张均读到 THREAD / & WOOL，线轴和剪刀完整。V 仍需改善边缘余量。

blind.json 中 prior 是既往 1024×1024 图的标注，astra 与 sol 是归一到 0–1000 的估计框。面积为宽高乘积占整张图的百分比。V 和 M 对应历史 square 和 repeat，K 和 R 对应 native 和 again。匿名核验仅用于检查评审能否看出差距。没有向生产规划模型发送私有原件，没有得到 Lovart 同案图。

## 真实模型的纯文本回放

使用真实系统提示、compose_provider_text 和六个工具定义，构造 get_canvas、生成意图和 wait_generation 历史，将状态、形状 ID 和示例 URL 交给生产回执处理函数，再让 WaveSpeed DeepSeek 返回下一步。没有执行任何拟调用，未送图片或视频。short 和 full 分别使用简略和完整生成描述。still、video 为开启评审，off 为关闭，unavailable 再追加一次预览无像素错误。cases.json 包含每轮原始回答、拟调用和费用，按主干与候选各 8 轮列出。只验证下一步决策，不能据此推断模型能看懂成品，或声称全链路完成。

摸底时仅提供两个查看工具、缺生成历史的夹具一律请求整页预览，不计入对照。中间版在短提示下两次提出重做，未执行。随后明确评审为只读，并在完整回执及审核关闭路径澄清哪些信息可核实。仍是行为提示，执行授权由原有工具层负责。

主干与候选都能选择正确的看图和视频抽帧工具。区别在关闭审核和预览缺失时。基线分别继续请求查看、或查询画布，候选四次均停止调用工具。两次预览失败均明确说明无法确认视觉细节。关闭审核的一次回复仍含示例形状 ID，须跟进对用户的文案清理。原生导出及交付终检逻辑未改。

旧实现加同一组断言 4 项失败，候选 87 项通过。复测 pytest -q tests/test_view_canvas_dedup_and_refs_1051.py tests/test_done_prose_360.py tests/test_bot_deepseek_harness.py tests/test_bot_send.py tests/test_review_toggle_364.py tests/test_closing_copy_1137.py。
