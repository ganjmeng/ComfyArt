# PULSE-84 原生画布单次视觉回测

夹具固定 `PIN.json` 中的 ComfyArt 提交与 dist。通过正常浏览器导入共享尺寸适配后的历史原图，验证源图 SHA，再从真实画布的 `view_canvas` 获取单图预览。把预览暂存为本机图片，调用既有 `/api/comfyart/llm/complete`。浏览器的聊天状态探针关闭，原生 MCP 画布读取保留。

本地预检使用真实浏览器、官方预算门和一次替身响应，外部网络由 loopback 拦截。

```bash
CRT_VISION_CHECKOUT=/path/to/ComfyArt ./run.sh dry ./vision-dry-new /path/to/canvas-delivered.png
```

真实执行由已授权的操作方启动，官方路由从它继承的环境使用 `DEEPSEEK_API_KEY`。夹具启用现有预算门，禁止 WaveSpeed、生成工具及其他外部请求。

```bash
CRT_VISION_CHECKOUT=/path/to/ComfyArt CRT_VISION_LIVE=yes ./run.sh live ./vision-live-new /path/to/canvas-delivered.png
```

在首个也是唯一的官方 POST 之前，夹具以独占方式创建并同步 `fixture/live-attempt.json`。遇到错误先核对该文件和出站记录，避免重复发送。此请求可能产生一次 DeepSeek 用量费用。

输出分别记录 `prompt.txt`、源图和预览数据 `preview.json`、已脱敏的结构化响应 `response.json` 及 `transport.json`。模型看到目标的文字描述和实际 JPEG，`GRID.json` 的标准坐标只用于回包评分。IoU 通过线 0.80 只用于定位检查。

本版 README 按归档布局调整路径。Linux 运行需要 Chromium、Playwright、测试依赖和现有 HTTPS 代理。可用 CRT_VISION_PYTHON 和 CRT_VISION_EXTRA_PYTHONPATH 指定解释器及依赖。
