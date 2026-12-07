# #21 KIGU · Seedream 第三张 After 原件回放

候选 `649c5773c75cde94c3f22bdfc01a96ad95278f38`。无凭据 Chromium 通过原生确认和落图链路回放第三张实图，保留真实供应商 MIME `image/jpeg`。供应商及画布原件均为 2048×2048 JPEG。画布 `/view` 返回 `.jpg`、`image/jpeg` 和 HTTP 200。原件与画布逐字节一致，SHA-256 为 `10910c7b36d332c2c1b7710801bf519b76f414a648f9a00d10ac7870e013de06`。

回放只到一张 After，零供应商外部访问、实际费用和第二阶段报价。原始场景、官方报价、付费回执及 JPEG 保留在该次新输出的 `fixture`。隔离夹具仅将生成的本地 JPEG 替换为已核验归档字节，并沿用其 MIME。源产品与原付费归档保持原样。 [原件回放回执](contact-exact-01/raw-replay-evidence.json) · [原生画布截图](contact-exact-01/03-native-after-anchor.png) · [原场景](contact-exact-01/fixture/scenario.json) · [原报价](contact-exact-01/fixture/official-quote.json) · [JUnit](contact-exact-01/browser.xml)

## 复测入口

```bash
./run.sh <Seedream变体目录> <已完成的原生付费归档> <原件完整SHA256> <新的结果目录>
```

入口适用于使用同一 MIME 感知夹具、已验证原生落图的 Seedream v4.5 2048×2048 JPEG。验证场景和原报价哈希、已归档原件及画布一致性后，才在只允许回环网络的浏览器测试中提供原字节。

第四张经双审通过的 After 以相同入口复跑，供应商和原生画布均呈现 2048×2048 JPEG，SHA-256 为 `b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782`。本目录保全 JUnit、明确回执及截图。正式任务原件、官方报价及场景不重复打包。 [第四张回放](clean-scene-exact-01/raw-replay-evidence.json) · [第三张实付](../1092-kigu-after-contact-649c5773/README.md) · [第四张实付](../1092-kigu-after-clean-scene-649c5773/README.md)
