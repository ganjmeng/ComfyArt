# #1214 · 迪化街原生交付

候选 c114ef5d，主干基线 a4c10f87。使用[同一 ZIP 和 CC0 来源说明](https://github.com/ganjmeng/ComfyArt/tree/82f34d08446e49abd3e86c4c5aff6c01a2099159/qa/facade-3058ba5f)。ZIP 提供一套明确参数，模型自主选工具，不测试多案优选。

1. 以 Reference 保留原始 JPEG，导入外部 ZIP，在 Composer 选中该技能。只向 WaveSpeed 的 DeepSeek 发送文本，限定七个工作区工具。11 次语言请求。模型读取 SKILL.md 和 layout.json，创建画板、背景、全图、横线和四层可编辑文字。第十次请求导出，第十一次结束。另有两次应用修订核对。
2. 本次真实会话完成且自检通过。实际 PNG 与既有脚本稿逐字节相同。热态截图在任何测试缩放前取得。原测试随后把 asset ID 传给 getShape，冷开等待超时。该次测试退出失败，保留原始结果。
3. 离线恢复同一次保存的十条原生记录、JPEG 与实际 PNG，使用 store.get 区分素材与图形。两版本分别保存到临时项目并独立重启 Chromium。拍照记录自然视口后才选中画板并实下 1×。两次下载都与真实会话导出一致。没有重复请求模型。见 views.json 和 run.json。
4. 快速回归可用 python -m pytest -q tests/test_native_artboard_export_1226.py tests/test_native_artboard_self_check.py -k 'transient or mcp'。基线有五个失败，候选全过。loop.xml 还覆盖重复调用限制等。完整恢复在工作区 comfyart-1214-current-model 中用 bash run-recover.sh NEW_DIRECTORY 复跑。

聚焦依据前端导出记录。多个画板或已编辑旧稿仍按全页打开。模型读包执行不等同于视觉审稿，未新增媒体生成。
