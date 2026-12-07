# 在原生画布重放音序器编辑

`GRID.json` 保存冻结成片的覆盖范围、列数、行状态和采样色。几何统一从每列边界计算，使用现有画板、矢量形状与可编辑文本工具。脚本在真实 Chromium 驱动原生上传、项目保存、重开和 PNG 导出。供应商未参与这一步。

使用同一次集成的源码及内置前端，产品仓库目录名为 ComfyArt。其提交为 `1d9e4c86b49b0e3c0e73aca1255b4c058bc971f4`，树为 `2a00cfd13906c2dde3226af98fad43cb09141e7e`，dist 为 `9cf1da23a2069f15eca22d699dc7c15b3fe70836`。

```sh
CRT_LOOPBACK=/path/to/qa/1136-crt-paid-e2bfeb6/fixture/shared/loopback.c \
CRT_PYTHON=/path/to/test-venv/bin/python \
./run.sh /path/to/ComfyArt /path/to/qa/1136-crt-shared-fit-43ec71bc/canvas-delivered.png /tmp/crt-grid-new
```

测试读取原生导出的 1x PNG，校验所有列边界、12 个亮格、覆盖区域之外像素一致，以及重开项目后可修改并还原一句文本和一个图层。此外，两条供应商计数均为 0。原生项目快照保留可编辑图层，输入图片在回放中重新上传到本机，快照里的图片 URL 采用该项目的相对地址。

如果现有的测试环境把 Playwright 装到 venv 之外，可通过 `CRT_EXTRA_PYTHONPATH` 指定其路径。脚本需要 Linux、Chromium 和 C 编译器，通过回环网络夹具隔离外部供应商。
