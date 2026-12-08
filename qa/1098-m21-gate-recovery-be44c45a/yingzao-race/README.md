# Gate 48018975207：Yingzao 深链接等待

官方 Gate 在 `a433b633` 的 `en-light` 里读取到输入区文本 `Fake`。该测试等输入框和品牌套件按钮显示，然后用固定 500 ms 推断技能已挂载。实际应用在初次项目保存之后处理深链接，并异步读取 skills 列表。输入框和品牌套件按钮先于技能卡片就绪。

用真实离线 Chromium 分别运行官方候选 `a433b6333016c9e9daad06f662bffdf54adc6019` 与此前绿色组合 `d90f0c18a08a6420b9e55803b7e687b6de010cdd`。两份生产代码和 dist 均经各自 Git 对象解包。在常速本机运行，两个原始测试均通过。暂缓实际本机 `userdata?dir=comfyart/skills` 回应后，两版都精确重现 `Fake` 和技能卡片数量 0。此时品牌按钮已就绪，隐藏提示数为 0。放行同一实际响应，按具有完整本地化名称的 `composer-skill-chip` 等待，两个版本都出现 `Yingzao Local Editorial Poster`，品牌按钮仍在且隐藏提示数为 0。

![暂缓技能列表时的原生输入区](candidate/before-catalog-response.png)

![技能列表就绪后的原生输入区](candidate/after-catalog-response.png)

每版原始用例和加强场景各通过一次。Agent 开始、供应商任务和非回环请求数均为 0。GitHub 官方轨迹取自已有 ZIP 的 `E2E.pure.log`。本机 Chromium 156，官方 Chrome 158。 [官方 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48018975207)

## 复跑

使用有项目测试依赖的 Python、Chromium、Git 和 C 编译器。为候选版本准备含已提交 dist 的专用工作树。运行器确认源码三项 pin，启动仅环回测试，并短暂放入测试文件，退出时清理。使用 `baseline.pins` 复核合成前绿色范围，使用 `candidate.pins` 复核官方首次候选。

```sh
NOTICE_PYTHON=/path/to/test-env/bin/python \
NOTICE_CHROMIUM=/path/to/chromium \
bash run.sh /path/to/ComfyArt candidate.pins /path/to/new-output
```
