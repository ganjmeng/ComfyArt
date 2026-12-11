# QA 独立 $0 回放：#1255 精确 `6ae8c4b5`

候选 head `6ae8c4b54d546113f2218e8718a37f1db62b9ce9`，tree `fd4fa4fe2821ab819bc3bd7a6f7f50051c3374ba`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。
基线 `c623efe5259d14b3224b5fe42a200aea316cf9fb`，tree `b4815363c195c604b1d40d5087d270e99d2629db`，dist 同为 `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。

用 review-assets `f1007a5b` 上 `qa/1254-native-export-terminal-copy-6ae8c4b5/` 的归档夹具独立回放。源画板取自 `eb835afd` 的 `qa/1100-yebai-paid-b0d10906/live/`，先前原生 A/B/C 取自 `e69e238b` 的 `qa/1252-yebai-reference-native-exports-8742e526/native-1x/`。本机浏览器改为 `/usr/bin/google-chrome`，临时目录改到 `/tmp`，断言未改。供应商花费 $0，媒体报价、上传、提交都是 0。没有重跑真实 SONA。

| 回放 | 结果 |
| --- | --- |
| 中文候选 `6ae8c4b5` | 1 passed in 23.62s |
| 中文基线 `c623efe5` | 1 passed in 25.94s |
| 英文候选 `6ae8c4b5` | 1 passed in 23.88s |

## 中文候选

- A+C 错板：终态 error，「画板导出核对未通过。已核实 1 张，仍缺 1 张。」完整交付末句未流出、不可见。冷重开后仍不可见。A、C PNG 与归档原件逐字节一致。
- 只有 A：同一句缺 1 张，交付末句不可见。冷重开后仍不可见。
- 零回执：终态 error，「画板导出核对未通过。已核实 0 张，仍缺 2 张。」交付末句不可见。冷重开后仍不可见。
- 正确 A+B：终态 done，末句「已按要求导出两张 1× PNG。」冷重开后仍可见。A、B 与归档原件逐字节一致。

## 中文基线

三个失败场景的最后助手文本都同时包含「已按要求导出两张 1× PNG。」和缺件句，交付末句可见。冷重开后 wrong-ac、missing-b、missing-all 的交付末句仍可见。正确 A+B 显示完成末句。

## 英文候选

- A+C：只显示 “Artboard export check incomplete. Verified 1, still missing 1.” 成功句未流出。冷重开后成功句不可见。
- 零回执：只显示 “Verified 0, still missing 2.” 冷重开后成功句不可见。
- 正确 A+B：末句 “Both requested artboards were exported as 1× PNGs.” 冷重开后仍可见。

冷重开都是新 Chromium 进程，历史消息重新载入，stored_blocks_equal 为 true，复开没有新增 planner 请求。

结论：精确 `6ae8c4b5` 的原生画板导出通过核验后才发布交付末句，QA PASS。
