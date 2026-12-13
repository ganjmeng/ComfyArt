# #1214 · 外部 ZIP 的导出回复

按 #1278 已发布的同一简报、workflow.txt、AB.zip、BA.zip 和 CC0 原照，在空项目中从 Composer 选择安装的外部技能。输入要求成功后一句话说明所选版式代号和关键取舍。将真实 DeepSeek 工具范围限制为 skill、get_canvas、create_frame、add_shape、place_image、add_text、export_artboard。模型处理文字规格，未接收照片像素。各轮无媒体生成或上传任务。测试器在首个无工具答案后停止外部请求。

cases.json 的 trial-AB / trial-BA 为 #1278 的历史原始答复，分别 10 / 12 请求，均只在追加建议提到替代方案 A。AB 为本次中间稿，明确 B 但多一句确认。final-AB 和 final-BA 对应 pins.json，9 / 11 请求。两次都将导出信息与 B 及排版取舍写在同一句里。AB 解释通栏与上下文字区的分工，BA 明确指出失去左右留白的代价。两版仍保留句首的尺寸和导出信息。

版式由实际照片坐标判定，且 PNG 须与该方案原生基准逐字节相等。另核对冷开工具栏下载。code_present 只统计对应独立字母，single_sentence 检查内部句末标点和换行，visible 核对浏览器正文是否包含完整模型答案（忽略空白）。历史轮无 DOM 留档记为 null。语义另读原文和截图核对。两个样本不代表稳定成功率或视觉审美排名。

旧代码加断言四个参数失败，候选 89 项通过。复验可运行 pytest -q tests/test_native_artboard_self_check.py tests/test_done_prose_360.py tests/test_review_toggle_364.py tests/test_closing_copy_1137.py 。
