# #1106 原生 Chromium 四图回放

本次验证源码 `befc01bd07e4ad4b7dd70d3460183d5bf9bd2787`，源码树 `103671f5256c432088f21e700940c2792e76d4b4`。与失败基线 `1d6ca768` 共享前端树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`，148 个受 Git 跟踪的前端文件逐字节一致。该候选已集成续图报价及浏览器接收后的阶段推进。相较于上一已验候选 `92524869`，本次源码差异仅为 `tests/test_product_packaging_quote_e2e_959.py` 的旧版浏览器夹具。本回放从广场真实入口运行，沿用独立的回放脚本。 [源码与产物锚定](pins.json) · [148 个前端文件的 SHA-256](tracked-dist-sha256.txt)

Lovart 历史运行采用 1200×1800 原品 JPG 和「用这张产品图做一套包装。」，以 A/A/A 确认三个问询选项，历史 89 积分，保有一张 3:4 锚图与三张 4:3 延展原图。ComfyArt 回放沿用该原始 JPG、同一句 brief 及 A/A/A。浏览器下载的上传文件 SHA-256 `5e963970…` 与归档原件一致。技能从广场直进画布 composer，问询三题均零预选。 [Lovart 原问询与四张原图](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/product-to-packaging) · [冻结用例](fixture/frozen-case.json)

![ComfyArt 三题零预选问询](chromium/01-question.png)

首张报价包含一条 3:4、2K 锚图。实际落图后才显示第二张报价，外盒、瓶标、内托均为 4:3、2K。两张报价均由浏览器点按确认，响应 HTTP 202。失败基线上的外盒延展行错报 3:4 且未提交。本次四条上游替身请求都完成，画布落图顺序为锚图、外盒、瓶标、内托。锚图引用 1 个原品，三张延展均引用相同原品和本轮实际落图锚图。两项输入 SHA-256 分别以 `5e963970…` 与 `e242d32f…` 开头，三条延展的引用顺序一致。 [首张报价](chromium/02-anchor-quote.png) · [报价、确认、请求与实际回执](chromium/evidence.json)

![ComfyArt 三张延展的第二次确认](chromium/03-extension-quote.png)

![ComfyArt 原图与四张模拟供应商输出](chromium/05-final-observed.png)

Chromium 测试通过，用时 7.92 秒。当前终局自检记录 expected=3、generated=4、placed=4、missing=0，仍由 [#1182](https://github.com/ganjmeng/ComfyArt/issues/1182) 跟踪自检分母。此回放独立校验已批准的四个部件、实际四次请求和四张成功落图。画布上的四张结果为本机供应商替身的合成测试图，用于证明几何与引用链路。真实供应商请求和实际支出均为零。 [pytest 日志](chromium/browser.log) · [JUnit](chromium/browser.xml)

## 复跑

在 Unix 工作区检出固定 SHA，安装项目测试依赖和 Playwright Python，且 `/usr/bin/chromium` 可执行。脚本临时在仓库测试目录挂载回放测试，调用结束清理链接，使用独立 HOME 和本地供应商、LLM。每次使用干净的输出目录。

```bash
export PACKAGING_CASE_DIR=/absolute/path/to/product-packaging-native-befc01b
cc -shared -fPIC -o /tmp/packaging-replay-loopback.so "$PACKAGING_CASE_DIR/fixture/loopback.c" -ldl
export PACKAGING_QA_LOOPBACK_PRELOAD=/tmp/packaging-replay-loopback.so
export PACKAGING_QA_ARCHIVE_DIR="$PACKAGING_CASE_DIR/inputs"
export PACKAGING_QA_PINS="$PACKAGING_CASE_DIR/pins.json"
export PACKAGING_QA_OUT="$(mktemp -d /tmp/packaging-replay.XXXXXX)"
bash "$PACKAGING_CASE_DIR/fixture/run.sh" native-same-input
```
