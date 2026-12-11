# QA 独立 $0 回放：#1253 精确 `c623efe5`

候选 head `c623efe5259d14b3224b5fe42a200aea316cf9fb`，tree `b4815363c195c604b1d40d5087d270e99d2629db`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。

用 review-assets `3324294b` 上 `qa/1252-yebai-final-native-exports-c623efe5/` 的归档夹具独立回放。下载的 README、loopback.c、loopback_fixture.py、run.sh、test_named_exports.py 与 SHA256SUMS 一致。源画板来自 `eb835afd` 的 `qa/1100-yebai-paid-b0d10906/live/`，先前原生 A/B/C 来自 `e69e238b` 的 `qa/1252-yebai-reference-native-exports-8742e526/native-1x/`。本机浏览器改为 `/usr/bin/google-chrome`，临时目录从 `/dev/shm` 改到 `/tmp`，Python 改为 `/workspace/.venv-review/bin/python`，断言未改。

回放 `1 passed in 15.95s`。供应商花费 $0，媒体报价、上传、提交都是 0。没有付费，没有重跑真实 SONA。

- 保留参考画板 C，请求 A+B，实际导出 A+B：终态 done，自检 pass，expected 2，placed 2，missing 0，placed_ids 为 A、B。末句「已按要求导出两张 1× PNG。」A、B 原生 PNG 为 2560×1440，与归档 8742 原件逐字节一致，与源图 RGB 差为空。
- 同一请求实际导出 A+C：终态 error，暂停 `stuck:self_check_failed`。自检 fail，placed 1，missing 1，placed_ids 只有 A。卡片写「画板导出核对未通过。已核实 1 张，仍缺 1 张。」A、C 原生 PNG 与归档原件逐字节一致。错板场景的助手文本仍包含脚本先前回复「已按要求导出两张 1× PNG。」，这是 #1254 / #1255 的文案范围，不是本层逐张核验的失败条件。终态卡明确未通过。
- 参考画板 C 及其子图层在两个场景后保持不变。
- 用本次真实 A+B 工具回执离线核对英文 “Export two artboards based on reference artboard C as PNG.”：自检 pass，placed 2，missing 0，placed_ids 为 A、B，无新增模型请求。

回执与归档 `exact-01/receipt.json`、`english-reference-receipt.json` 逐字段一致。

开场总览 `three-artboards.jpg` 的下排中间和右侧画板尚未绘出图像。随后两张终态截图的上下两排都显示野白画面，且导出 PNG 与源图 RGB 一致，因此不把开场截图的未绘出当成导出失败。

结论：精确 `c623efe5` 的共享 MCoT 逐张核验点名原生画板导出，QA PASS。
