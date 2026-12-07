# #25 野白方向板 B/C 可编辑色板原型

使用第二轮实付原图 B「暗房田野」和 C「田野笔记白」。ComfyArt 原生画布通过共享 MCP 工具创建两张 2560 × 1440、16:9 画板。每张新增 5 个原画取样的纯色色块和 6 个可编辑文字。选用原画页脚空带，人物、主文案及其余像素保持原样。

- `native-02/board-?-canvas.jpg` 是浏览器画布截图，适用于 PR 内嵌预览。
- `native-02/board-?-editable.png` 是画板原生 1× PNG 导出。编辑能力由画布对象保留，PNG 是合成快照。
- `native-02/receipt.json` 记录原图与导出的 SHA-256、编辑后恢复的实际画布对象及像素变化。像素边界为左上含、右下不含。`browser.xml` 和 `browser.log` 保存原生回归结果。
- `layout.json` 固定取色位置、页脚边界及文字色。每个色块使用原图 5×5 邻域的 RGB 中位数。

测试复查原图空白画板导出与供应商原件 RGB 像素相等，再确认色板合成只改变页脚。三次正常重开验证原件 SHA-256、色块和文字仍在，且文本可改写、保存及还原。原生回放使用临时本地项目。方向选择卡、平台审批和原实付流程没有写入任何状态。本轮供应商请求和新增费用均为零。

## 复跑

`pin.json` 固定 `HEAD`、`HEAD^{tree}`、`HEAD:dist`。提供干净检出、两个原始文件所在目录、已安装的 Chromium/Playwright、项目 Python 依赖和共享回环防护 `loopback.c`。`run.sh` 清空测试进程环境，并启用该防护。文件名及散列可在 `layout.json` 校验。

```bash
YEBAI_TEST_PYTHON=/path/to/venv/bin/python \
YEBAI_LOOPBACK_SOURCE=/path/to/existing/loopback.c \
bash run.sh /path/to/pinned/ComfyArt /path/to/corrected/paid/originals /path/to/fresh/output
```

如果 Python 运行时与项目环境分别安装，`YEBAI_TEST_PYTHONPATH` 可传入额外 `site-packages`。Chromium 需要系统已装中文字体以和原生截图对照。
