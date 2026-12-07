# 截图复跑入口

准备 `PIN.json` 指定的干净 ComfyArt 检出、原生 Chromium 和该项目已有测试依赖。下面命令使用本机回环，运行现有 #46／#1194 恢复夹具。测试只捕获第二标签页已更新后的画面。

```bash
qa=/path/to/review-assets/qa
RECOVERY46_BASELINE="$qa/1192-photo-split-native-66b4b414" \
RECOVERY46_SUPPLEMENT="$qa/1194-recovered-history-fa84b472/fixture" \
REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/ComfyArt fixture/PIN.json \
  /path/to/review-assets/911/lovart-ai/photo-split-poster \
  "$qa/product-packaging-native-befc01b/fixture" /tmp/comfyart-1194-observer-screenshot
```
