# #1106 原生 Chromium 回放

回放固定源码 `1d6ca7686fe2dfec669c1269274a22887604aeec`、源码树 `cddbf82018234975cc749ec195eef3d03f3bb3c2` 与前端产物树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`。核对了全部 148 个受 Git 跟踪的前端产物。同期 GitHub Draft #1111 仍在 `f9e06b0`。 [源码与产物校验](checkout-provenance.json) · [PR #1111](https://github.com/ganjmeng/ComfyArt/pull/1111)

完全沿用 Lovart 归档的 1200×1800 原品 JPG 和「用这张产品图做一套包装。」。浏览器上传的图片逐字节匹配原件。技能广场直进画布 composer，一张三题零预选问询选择护肤精华油、琥珀棕加暖沙白、外盒加瓶标加内托。问询前观察到 0 次询价、0 次图像 POST 和 0 次上游上传。Lovart 原历史用例耗 89 积分，交付了四个部件的原图。 [冻结 Lovart 输入与原图](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/product-to-packaging) · [冻结用例 JSON](fixture/frozen-case.json)

![ComfyArt 的三题零预选问询](chromium/01-question.png)

两次真实确认均由 Chromium 点按且返回 HTTP 202。首轮 1 条 3:4、2K 报价和生成成功，锚图实际落于画布，随后发三条续图报价。第二轮报价在上游替身前被记录为 3:4、4:3、4:3，外盒首行错误沿用了锚图比例。用户确认第二张卡后，外盒被运行门禁拒绝，未发对应 POST。瓶标和内托分别引用实际上传图和实际落图锚点，按 4:3、2K 生成并落图。浏览器最终保存三张模拟输出与原品上传图。 [首张报价](chromium/02-anchor-quote.png) · [实际报价参数、确认、图像提交与回执](chromium/evidence.json)

![ComfyArt 等待用户确认三条续图报价](chromium/03-extension-quote.png)

![ComfyArt 最终画布，包含原品、锚图、瓶标与内托](chromium/05-final-observed.png)

测试根据冻结的四个已批准部件独立断言，在 8.36 秒后记录三项差异。当前自检结果把已生成的三张计为 expected=3，因此返回通过。此回放的图像部署到本机供应商替身，所有供应商媒体均为已归档的可辨别合成测试图，真实外部请求与真实供应商支出均为零。Lovart 图可进行历史参照，合成测试图用于验证调用、几何及字节关联。 [Chromium pytest 输出](chromium/browser.log) · [JUnit](chromium/browser.xml)

## 复跑

在 Unix 工作区检出固定 SHA，安装项目测试依赖和 Playwright Python，且 `/usr/bin/chromium` 可执行。下面的脚本临时将回放测试挂到仓库测试目录，调用结束后移除链接。它从干净环境运行，并用本地服务器和回环限制拦截真实供应商访问。每次使用新的输出目录。修正规格后，测试仍按四个已报价行的同一完整标准判断。

```bash
export PACKAGING_CASE_DIR=/absolute/path/to/product-packaging-native-1d6ca76
cc -shared -fPIC -o /tmp/packaging-replay-loopback.so "$PACKAGING_CASE_DIR/fixture/loopback.c" -ldl
export PACKAGING_QA_LOOPBACK_PRELOAD=/tmp/packaging-replay-loopback.so
export PACKAGING_QA_ARCHIVE_DIR="$PACKAGING_CASE_DIR/inputs"
export PACKAGING_QA_PINS="$PACKAGING_CASE_DIR/pins.json"
export PACKAGING_QA_OUT="$(mktemp -d /tmp/packaging-replay.XXXXXX)"
bash "$PACKAGING_CASE_DIR/fixture/run.sh" native-same-input
```
