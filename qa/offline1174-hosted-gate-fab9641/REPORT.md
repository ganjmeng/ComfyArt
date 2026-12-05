# #1174 动态海报首轮托管完整门禁

GitHub Actions 在 Ubuntu 22.04 标准 runner 检出 `fab9641102d759ccc936f35e3479cf8b447bff85`，校验源码树 `a0cc2000088b20c663061d62950f952e983f2058` 和 `dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`，随后在只启用回环接口的命名空间内执行原版 `scripts/gate.sh hosted1138 --require-node`。内核 `6.8.0-1073-azure`，工作流提交 `d071469db3c42e2c29fa388991556f2d24984e72`。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47579456286/job/145860317426) · [原始输出](stdout.log) · [运行时](runtime.txt)

| 检查 | 收集 | 通过 | 失败 | 设置错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UNIT | 6,782 | 6,754 | 2 | 0 | 26 |
| E2E | 218 | 218 | 0 | 0 | 0 |

TypeScript 和 Vite 通过。完整门禁退出 1。两处 UNIT 失败来自现有源码断言。一处要求 `queuePrompt` 调用在原来的第四个参数处闭合，当前第五个参数传递批准的价格上限。另一处只识别用括号开头的内联处理器，当前在同一命令注册表通过具名函数注册 `animate_image`。修订 `b6f655bb` 更新这两份测试并保留相同 `dist` 树，相关 20 项本机通过，完整门禁以新 SHA 重跑。 [异常清单](gate-exceptions.tsv) · [断言失败原文](UNIT.pure.log) · [测试修订](https://github.com/ganjmeng/ComfyArt/commit/b6f655bbef1293eaa87778a9ea948daf983251b9) · [新 SHA 门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47580912405)

浏览器放入模拟图片的截图与 UNIT、E2E 原始日志来自 Actions artifact `15958311164`。本地计算的压缩包 SHA-256 与 GitHub API 的 digest 一致。真实供应商费用为零。 [前后对照画布](before-after-placed.png) · [游戏美术画布](game-art-placed.png) · [压缩包哈希](artifact-sha256.txt)
