# QA #1257 当前画板内容版本核验

精确 head `eeb3887955d1370b2a067c03f43f5b38f7113c69`，tree `5337dc4ef6b6a72abfe73065805bd2d7d178c17a`，dist `d97f6dc535852a6912faa0757e69d7127f85ca72`。

独立 `$0` 回放使用 review-assets `827209fd783583a86663b179a372d7f65af3e461` 的 `qa/1256-artboard-export-revision-eeb38879/browser/fixture/`。源图来自 `qa/1100-yebai-paid-b0d10906/live/`，sha256 与夹具钉住的 board-01/02/03 一致。先前 A/B/C 原生 PNG 来自 `e69e238b` 的 `qa/1252-yebai-reference-native-exports-8742e526/native-1x/`。新版 A 对照件来自 `4710ca92` 的 `native-1x/A-current.png`，sha256 `88b7f7a12ef6a891960fc8125465f82390395a75c0e2499ceaf4365e8139c1a3`。

结果：`1 passed in 26.27s`。供应商花费 `$0`，媒体报价、上传、提交均为 0。没有重跑真实 SONA。本机浏览器改为 `/usr/bin/google-chrome`，临时目录从不可执行的 `/dev/shm` 改到 `/tmp`，断言未改。

| 用例 | 终态 | 自检 | 完成句 |
| --- | --- | --- | --- |
| stale-a：导出 A 后修改 A，再导出 B | error | fail，expected 2，placed 1，missing 1，过期的是 A | 没有「已按要求交付当前版本的 A、B 两张 1× PNG。」可见「画板导出核对未通过。已核实 1 张，仍缺 1 张。请重新导出已修改的画板。」 |
| refreshed-a：编辑后同轮重导 A | done | pass，placed 2，missing 0 | 有完成句 |
| outside-edit-c：只改参考画板 C | done | pass，placed 2，missing 0 | 有完成句 |

普通画布读取 57 个图层、20,580 字符。六次定向核验各 572 字符。原始 A、B 与归档原件一致。新增文字都是「QA 02 - FRESH REVISION」。

结论：精确 `eeb38879` 的当前画板内容版本核验，QA PASS。
