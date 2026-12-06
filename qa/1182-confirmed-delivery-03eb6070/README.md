# #1182 原生 Chromium 完整与缺项回放

两例沿用 #1106 冻结原图、未预选的 A/A/A 问询和两张真实应用报价卡。第二张报价均有外盒、瓶标、内托三行。浏览器和结算后端走正常入口，模型规划和供应商由本机替身驱动。

每例都要取得两个不同 ask ID 的 HTTP 202 Start 回执。原图与锚图引用依序校验 SHA-256。自检列出的画布 ID 必须与该例真实落图 ID 逐一相同。

- `complete` 提交主图、外盒、瓶标和内托。终态要求 `expected=4`、`generated=4`、`placed=4`、`missing=0` 和 `self_check=pass`。
- `missing` 第二次 Start 后只修改外盒的提交提示词，由真实报价门禁拒绝。终态要求 `expected=4`、`generated=3`、`placed=3`、`missing=1` 和 `self_check=fail`，并在机器缺项或终态缺项文字中点明「外盒」。

## 复跑

使用已经构建并提交 `dist` 的候选工作树。脚本保留此次源码和产物树、浏览器日志、JUnit、截图及结构化证据。工作树临时挂载一个测试链接，退出时自动清理。每次使用新输出目录。

```bash
bash /workspace/scratch/comfyart-1182-native-replay/run.sh \
  /path/to/ComfyArt \
  <40-character-candidate-commit> \
  /tmp/comfyart-1182-chromium-<unique-suffix>
```

一次命令顺序运行两例。每例拥有独立的 pytest 进程、HOME、用户目录、服务端和 Chromium 会话。环境清空继承变量并通过回环网络拦截限制访问。默认 pytest 是 `/workspace/.comfyart-test/bin/pytest`，可通过 `COMFYART_QA_PYTEST` 更换。必要时可用 `PACKAGING_QA_TEST_PYTHONPATH` 指定本地测试依赖目录。

两例的截图、`browser.log`、`browser.xml` 和 `evidence.json` 分别写入 `complete/` 与 `missing/`。根目录的 `results.tsv` 记录各例退出码。
