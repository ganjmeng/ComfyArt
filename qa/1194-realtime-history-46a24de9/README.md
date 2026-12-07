# #1194 最终候选跨标签页与历史恢复回测

精确集成提交 `46a24de97cf8c931f64d6103179b738279f29e71`，Git tree `156f81fde3fbb7e88f8a351d94a43e1730e1b102`，`dist` tree `95e5a6b343cf7d458e149ff9d8ca0bf6c2399c29`。此原生测试通过（23.48 s）。该集成包含源码提交 `a2979881` 并沿用已冻结的 #46 浏览器路径。 [机器回执](EVIDENCE.json) [JUnit](browser.xml)

原标签页的海报任务经同一任务查询 400→200 恢复。原已结束的聊天只追加一份回执，费用字段保留未知。第二标签页保持打开，虽显示项目版本旧提示，仍从 `1/2` 原地更新到 `2/2` 并显示两张同字节缩略图，页面导航数为 0。并行重发两个相同快照保存并重新打开历史后，回执仍只有一份。恢复期间未增加报价、供应商提交、素材上传或规划调用。新增费用 $0。

本轮回测覆盖完成任务的交付恢复与跨标签页历史。停止状态由对应源码门禁覆盖，本浏览器回放未触发停止分支。本轮保留回执，先前 `cc4c874c` 的截图单独归档。 [已归档第二标签页截图](../1194-realtime-screenshot-cc4c874c/REPORT.md)

## 复跑

需要干净的精确 ComfyArt 检出、Linux Chromium、C 编译器及项目测试依赖。沿用已封存的回环夹具，使用此目录的 `PIN.json` 和全新输出目录。

```bash
qa=/path/to/review-assets/qa
RECOVERY46_BASELINE="$qa/1192-photo-split-native-66b4b414" \
RECOVERY46_SUPPLEMENT="$qa/1194-recovered-history-fa84b472/fixture" \
REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash "$qa/1194-realtime-history-cc4c874c/fixture/run.sh" \
  /path/to/ComfyArt /path/to/this/PIN.json \
  /path/to/review-assets/911/lovart-ai/photo-split-poster \
  "$qa/product-packaging-native-befc01b/fixture" /tmp/comfyart-1194-46a24de9
```

如需额外测试依赖路径，可设置 `REPLAY_PYTHONPATH`。 [测试摘要](browser.log)
