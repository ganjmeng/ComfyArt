# Dihua Street · #1232

使用 #1231 的 CC0 照片，输入 SHA-256 见 receipt.json。所有图层由原生 MCP 创建，无模型或供应商请求。以下为本机集成复测范围。

1. 在 960×840 画板上使用 place_image 放置照片。添加可编辑标题 Dihua Street，调用 export_artboard。比对画板、服务器文件与返回的 PNG 哈希。
2. 确认项目快照已含原图、画板、照片和标题。关闭 Chromium 进程，另启浏览器，读取指定画板的修订，20% 下首次导出。选择工具栏 1× PNG 关闭背景并实际下载。与第一步结果逐字节比较。
3. 改标题为 Dihua Street · Taipei，复核内容版本和文件哈希变化，差异限标题区域。比较 87% 和 20% 导出，复查原始 JPEG 及第一版 PNG 链接。
4. 仓内的快速回归运行 pytest -q tests/test_native_artboard_self_check.py tests/test_native_artboard_export_1226.py tests/test_artboard_export_session_1226.py 。真图验证使用上述独立素材。

此次验证导出与内容核对。海报创意和 Lovart 同案对比独立验收。
