# QA #1251 精确 e5e048f5：$0 Composer 回放 r9

精确 head `e5e048f5a00d1706808d911a8cd6ef5919e13156`，tree `3bf6f963ab18d139c43a1a24c3002b0aa46af0f7`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。回放前后检出干净。

回放进程用 `FONTCONFIG_FILE=fonts.conf`，把 Arial 指到 Liberation Sans。本机默认 `fc-match Arial` 是 Arimo。供应商费用 $0，媒体报价、上传、提交都是 0。没有重跑真实 SONA。pytest：`1 passed in 10.37s`。断言要求导出等于归档 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`。

## 结果

| 语句 | 终态 | 导出 |
| --- | --- | --- |
| 已保存的 SONA 指令 | done，自检 pass，收尾「已导出完成的画板 1× PNG。」 | `0f494006`，与归档逐字节一致 |
| 请导出完成的画板为 PNG。 | done，自检 pass，收尾同上 | `0f494006`，与归档逐字节一致 |
| 禁止生成媒体。导出成功后用一句话汇报。 | done，自检 skip，回复「收到。」，无工具、无导出 | 无 |
| 点名 `shape:unrelated-test`，工具实际导出 SONA 画板 | error，`stuck:self_check_failed`，placed 0，missing 1。「画板导出核对未通过。已核实 0 张，仍缺 1 张。」 | 导出的是 SONA `0f494006`，不能算点名画板已交付 |
| 原指令另加「另外请生成一张新图。」 | error，`stuck:self_check_failed`，generated 0，placed 0，missing 1 | 工具导出了 SONA `0f494006`，但自检失败并暂停 |

四张导出 PNG 的 SHA-256 都是 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6`，与 `/workspace/qa-1263/inputs/after-1x.png` 逐字节一致，像素差为 0。

## 先前候选

- r5 / r6 导出是 `ccb1a1d4`。r6 的 pytest 通过，是因为当时断言对照的是本机 Arimo 下的 `ccb1a1d4`，不是归档 `0f494006`。r6 不能当归档字节通过。
- r7 给无关画板加了内容，规划器导出了点名的 `shape:unrelated-test`，终态 done、自检 pass，所以这一负例没有按归档口径失败。r7 不能当负例通过。
- review-assets `d26ec44f` 的 `qa/1251-native-export-wording-composer-e5e048f5/` 导出是 `fe2d3103`。独立比对：与归档差 11891 像素，都在左侧文字带，右侧照片区差 0。这批画面是精确 `e5e048f5` 的 Composer 截图，但导出不能当字节通过。r9 在 Arial 落到 Liberation Sans 后对上了归档，说明 `fe2d3103` 的中文差异不是 `e5e048f5` 导出字节必然对不上。

截图是这次 r9 的 Composer 终态，不是 `ab6da06a`，也不是离线归档 `3b9a3fbf`。
