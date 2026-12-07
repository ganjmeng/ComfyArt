# #40 SOLA Hearth 双语网页原型

沿用已签收的 ComfyArt 首屏原件 `qa/pr1130-60baabb3/ws_b7ac32535bb1_0.png`，2560×1440，SHA-256 为 `d934e7320f10ecd628fdf99ab32ca3887d601ddc8bf597f2554948ef7ecc1309`。首屏遵循历史问卡选择，呈现柴火暗调、中文优先和一个订座按钮，季节菜单放在首屏下方。Lovart 冻结基线选柴火琥珀夜色、暖色衬线和完整版，止于 Code ready。 [历史首屏范围](https://github.com/ganjmeng/ComfyArt/blob/83f6c2753f8982fa23ac91a2827db37082ccd91c/qa/pr1130-60baabb3/ws_b7ac32535bb1_0.png) · [Lovart 冻结记录](https://github.com/ganjmeng/ComfyArt/tree/b73420ddd4aa05595859414a20b0346153c9727c/911/lovart-ai/restaurant-website)

网页原型沿用上海安福路、炭烤海鲜、手工酸种面包和自然酒，提供品牌故事、三类可切换季节菜单、到店信息和本地订座预览。没有加入营业时间、门牌、联系方式、单品、价格、主厨履历或评价。日期、时间和人数在本地验证并显示预览，无提交请求。

Chromium 在固定 `fcee11d6` 上通过真正的 HTTP MCP `place_html` 和原生沙盒 Preview，完成 1440×900 及 390×844 复验。页面随项目保存并重开，浏览器从同源路径解码原始 PNG，两种宽度均无横向溢出。桌面切换菜单支持键盘，两种宽度均通过订座必填校验和预览。窄屏测试从原生桌面 Preview 打开后调整 iframe 宽度，验证范围是网页响应式而非手机画布工具栏。供应商报价、提交、预约网络请求和新增支出均为 0。

- [桌面原生首屏](native-03/01-desktop-native-hero.jpg)
- [桌面季节菜单](native-03/02-desktop-seasonal-menu.jpg)
- [390px 移动首屏](native-03/03-mobile-hero.jpg)
- [390px 本地订座预览](native-03/04-mobile-local-reservation.jpg)
- [回执](native-03/receipt.json) · [Chromium 测试](native-03/browser.xml)

## 复跑

`prototype.html` 是网页模板。浏览器测试用已验证的同源媒体地址绑定模板中的图片标记，使用产品自带沙盒。启动器清空环境并通过共享回环夹具隔离外部网络。需要 `pin.json` 指定的干净检出、已安装的 Chromium/Playwright QA Python、C 编译器和可写临时目录。使用 `/dev/shm` 或通过 `SOLA_QA_TEMP` 指定测试临时目录。

```bash
SOLA_QA_PYTHON=/path/to/qa/python \
bash ./run.sh /path/to/clean/ComfyArt /path/to/review-assets /path/to/new-results
```

此原型用于补充网页交互验收证据。自动生成整套网站、正式发布和真实订座未纳入本次验证。
