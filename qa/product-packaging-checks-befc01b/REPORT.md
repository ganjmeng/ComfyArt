# #1111 双语兼容回放

正式 Draft `befc01bd07e4ad4b7dd70d3460183d5bf9bd2787`，前端树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`。最新变更只迁移旧报价测试的入口到当前技能 composer。旧版一张四图报价和新两张报价的实际浏览器回放均通过。

同提交三个邻接套件共 12 项 Chromium 测试通过，覆盖中文、英文、旧单卡报价、必要参数和包装问询。上一产品源码的 1,242 项定向测试和 148 件重复构建与本提交同产品代码。所有请求均使用本机替身。

[同提交回放、截图与输入](../product-packaging-native-befc01b/REPORT.md) · [12 项 Chromium 日志](befc01bd-neighbor-chromium.log) · [逐项 JUnit](befc01bd-neighbor-chromium.xml) · [原版门禁及同产物对照](https://github.com/ganjmeng/ComfyArt/actions/runs/47666570573)
