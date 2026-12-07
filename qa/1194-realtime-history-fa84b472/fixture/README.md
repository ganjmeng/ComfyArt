# #1194 跨标签页复跑

本用例沿用已经发布的 #46 recover 和 #1194 历史完成夹具。先让第二标签页打开同一项目的历史对话，再由第一标签页恢复既有任务。第二标签页的任务历史读取故意维持 HTTP 400，项目保存被拦截，测试只观察其收到的真实服务器事件与 DOM 变化。全程没有截图或外部供应商。

```bash
qa=/path/to/review-assets/qa
RECOVERY46_BASELINE="$qa/1192-photo-split-native-66b4b414" \
RECOVERY46_SUPPLEMENT="$qa/1194-recovered-history-fa84b472/fixture" \
REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/ComfyArt fixture/PIN.json \
  /path/to/review-assets/911/lovart-ai/photo-split-poster \
  "$qa/product-packaging-native-befc01b/fixture" /tmp/comfyart-1194-second-tab
```

候选必须与 `PIN.json` 的 HEAD/tree/dist 一致。需要 Linux、Chromium、C 编译器及已有测试依赖。输出包括第二标签页机器回执、底层原生流程回执和 JUnit。`REPLAY_PYTHONPATH` 可补充环境依赖。
