# SONA Mini 2 · 外部 ZIP 原生补光的真实文本验收

精确 ComfyArt b914a5b535eccaa132b384fedd002f9d54c89dba，tree ffc772e000fb85ff9cb6bfaa0ad305186376007b，dist d97f6dc535852a6912faa0757e69d7127f85ca72。主画板由同一张 SONA 实付商品图及既有文字和两层尾影在本机原生重建。新外部 ZIP 包含技能定义和一个补光动作。 [冻结输入](frozen-input.json) · [技能 ZIP](sona-native-top-light-local.zip)

![实际 DeepSeek 文本规划完成后，原生画板和应用交付结果](live-composer-done.jpg)

同一入口先走回环完成一次真实原生补光、1× 导出和重开验证。随后 WaveSpeed 的 DeepSeek V4.1 Flash 完成定义、附件、画布元数据、添加一层、导出和复核内容版本的六次工具调用。真实应用终态为 done，导出 1、验证落板 1、生成 0、缺失 0。七次语言请求均为 HTTP 200，逐次供应商报告合计 US$0.013974516。图片外传、图片 token 和媒体报价、上传及提交均为 0。 [回环回执](offline-receipt.json) · [真实原生回执](live-receipt.json) · [供应商用量](provider-usage.json) · [真实工具顺序](native-tool-timeline.json)

| 原生证据 | SHA-256 |
| --- | --- |
| 同源 A，既有两层尾影 | 0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6 |
| B，1280×720 1× 实际导出、冷重开工具栏导出 | de949f74f7759fdb1719ecd12a3cbbfd11ac1913b21854eaca86fb153e9c258d |

两条路径与已有 B PNG 同字节。48,592 个 RGBA 变化均在补光区。产品、文字、CTA、旧尾影和区外均为零像素变化。核对保存的 17 个文字层时记录了浏览器自动测量产生的高和自动宽变化，作者设置与可见文字保持一致。 [持久完成句](persisted-completion.json) · [文字测量记录](calculated-layout-measurement.json) · [冷重开工具栏截图](live-cold-toolbar.jpg)
