# #1122 共享栅格倍率的组合复跑

以 #1122 当前精确 Draft `eadf276e` 为父，在独立候选应用 #1212 的共享栅格导出修复与相邻测试，构建候选 `43aa9b61`。对该同一源码与 dist 的两次 Chromium 重开加相邻测试均为 13/13。精确前端 UI 的 PNG 1× 下载为 1080×1920，与画布 1× 渲染的 SHA-256 同为 `ed33cb07…`。真付费输入与两层可编辑文字同上级证据。没有新供应商调用。此处为组合验证，Draft `eadf276e` 的实际 2× 下载见上级旧树回执。

包内的 Git 对象仅含相对于 `eadf276e` 的新对象。依赖该父提交的对象仓库。 [源码补丁](shared-export-source.patch) · [精确前端及源码 pin](candidate.pins) · [Git 对象](candidate.pack)

准备包含 `eadf276e` 的干净检出和 Node 依赖，按上级 README 设置两个已付原件的文件路径和测试 Python。默认从原检出取 node_modules，可用 `COMFYART_NODE_DEPS` 指向等价锁版本。使用 `COMFYART_TEST_DEPS` 补入额外 Python 测试依赖路径。

```bash
COMFYART_REPO=/path/to/eadf276e/ComfyArt \
COMFYART_TEST_PYTHON=/path/to/test-env/bin/python \
SPLASH_LAYOUT_ALPHA=/path/to/paid-alpha.png \
SPLASH_LAYOUT_BACKGROUND=/path/to/paid-hidream.png \
bash replay.sh /tmp/splash-shared-export
```
