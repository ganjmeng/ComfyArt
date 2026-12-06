# 回放 ACP Usage

在 Linux 准备 Python 3.12、项目的 requirements 和 requirements-test、Playwright 1.62.0、系统 Chromium、Node 依赖和 C 编译器。保留目标仓库的已提交 dist。使用经过核对的 checkout 和新结果目录。脚本验证 Git SHA 与 dist 树，在干净环境中限制网络为回环。测试使用波动的本机报价和本机余额，不会访问实际供应商。

```bash
USAGE_PYTHON=/path/to/venv/bin/python USAGE_CHROMIUM=/path/to/chromium \
  ./replay.sh /path/to/ComfyArt 82b8edb133fd4baf98c77f02cd97938a16837544 /path/to/new-baseline-results 2

USAGE_PYTHON=/path/to/venv/bin/python USAGE_CHROMIUM=/path/to/chromium \
  ./replay.sh /path/to/ComfyArt d019c13eef1d6232b635e0b1fea8e3dea8e8d439 /path/to/new-candidate-results 1
```

每次运行两条 Chromium 流程。第一条走普通成功回执，核对刷新前后的报价、持久账本、默认列表和两页分页。第二条让已接受的本机供应商任务在命令过期后才返回任务号，核对金额未知的列表状态。截图和有限的结构化结果分别写入结果目录。
