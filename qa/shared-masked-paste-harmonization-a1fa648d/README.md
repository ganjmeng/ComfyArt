# 共享局部重绘界面接入与晨屿实际裁片回放

在局部重绘的羽化旁加入「融合边缘」，英文为 Blend edges，默认关闭，移动对象面板仍走原交互。勾选后请示报价和实际确认携带相同的本地处理标志。同一张实付裁片的原像素、原图和浏览器蒙版固定。候选 `a1fa648d` 基于共享后端 `e71c7f7c`，TypeScript 检查与前端构建通过。 [固定版本](ui-pin.json)

| 原生 Chromium | 断言 |
| --- | --- |
| 中文、默认关闭 | 真正的原生回贴逐字节复现有接缝的实付画布，报价和确认都没有启用融合 |
| 中文、开启 | 报价和确认携带启用意图，结果记录 applied，画布逐字节复现已审图的纸面衍生图 |
| 英文与移动 | 英文有默认关闭的 Blend edges，切换到移动后此选择不可见 |

同一个历史已付裁片经回环供应商验真。两组原生输出蒙版外零像素变化，纸面 P90 从 8.42 降至 2.79。三条 Chromium 用例通过，新增外部供应商访问和费用均为零。

![原生局部重绘中「融合边缘」开启](native-on-01/01-native-mask.png)

![默认与启用两张实际原生画布，包含两倍瓶标](native-canvas-default-vs-blend.jpg)

[默认回执](native-default-01/blend-replay.json) · [开启回执](native-on-01/blend-replay.json) · [英文与移动回归](native-english-02/browser.xml) · [后端精确回放](../shared-masked-paste-harmonization-e71c7f7c/README.md)

提交 `f0c15fe8` 在仓库现有打包校验中登记这两条中英案文的确切键值，原有语言资源的基准散列仍由测试核对。应用与前端产物和 `a1fa648d` 一致。定向 84 项通过。 [追加提交](shipping-review-pins.txt) · [定向回归](final-locale-pins.xml)
