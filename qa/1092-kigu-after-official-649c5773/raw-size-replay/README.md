# #21 KIGU 白橡木书桌 · After 实物尺寸负例回放

#1092 候选固定为 `649c5773c75cde94c3f22bdfc01a96ad95278f38`，树 `8766b140bec0020394c9ae6b5c6bd4d6dff2c4bc`，打包树 `a64edaa36018cba320c26d7f124f320f32354ef5`。复用原生 Chromium、B/B/A 问答、原生确认与 Flare `1:1`、`2k` 路由。回环服务只替换首张基准图的响应字节，提供已付费归档的 PNG，浏览器仍发送 2048×2048 应用请求。

供应商原件和实际画布均为 1920×1920，SHA-256 同为 `985c135e6feb90389dd21dd439919cb37d8ed398afe4182671d6887c6fe38752`，逐字节匹配付费原件和画布下载。用例通过是因为复现了尺寸不符，交付的物理尺寸验收仍暂缓。回放只到一张 After，无参考图、上传、第二阶段报价和外部供应商请求，实际费用为零。

[尺寸负例回执](exact-1920-native/size-negative-evidence.json) · [原生画布截图](exact-1920-native/03-native-after-anchor.png) · [浏览器 JUnit](exact-1920-native/browser.xml)

只读复跑使用 `./run.sh /path/to/new-result`。归档脚本、钉点来源、原始付款归档和回放回执即可通过哈希重新核对实际像素，生产文件无需改动。
