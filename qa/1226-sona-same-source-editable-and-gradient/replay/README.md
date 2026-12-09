# SONA 同源可编辑首屏回放

固定案例来自 [MCoT #1226](https://github.com/ganjmeng/ComfyArt/issues/1226)。用同一份产品原图核验外部 Skill 的读取、原生组稿、局改、重开与导出。真实参考 PNG 从项目证据库取，SHA-256 为 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`。

准备 [渐变候选](https://github.com/ganjmeng/ComfyArt/commit/fec8dac6434bdf1607305ec0dc539ec96534f851) 的干净检出，安装该仓库测试依赖、Playwright Chromium 和构建测试所需字体。使用 Linux、C 编译器和 jq。将本目录全部文件下载到同一位置，再执行下列命令。第二个参数应指向尚未创建的输出目录。

```bash
export SONA_EXPECTED_HEAD=fec8dac6434bdf1607305ec0dc539ec96534f851
export SONA_EXPECTED_DIST=a41783faa3bae71e5dcfcd4a735865412c30d4f1
export SONA_EXPECTED_HERO_SHA=36ac6a34b476abdcaf88e9d033c793ab3fc342b5ca3e5b23ed4cc73dce1289d9
export SONA_WEIGHT_PLAN=1
export SONA_LAYOUT_DATA="$(pwd)/layout.json"
bash replay-external.sh /path/to/ComfyArt /path/to/new-output /path/to/supplier-anchor.png
```

普通 Composer 导入外部 ZIP，通过三页读取布局附件，创建 19 个文字层和 4 个渐变对象。项目重开后将「全向声场」改为「全域声场」，再次重开验证，记录导出变化范围，再还原并验证工具栏 PNG 与初次导出同字节。回放输出包括 ZIP 原件、测试报告、导出图及 `receipt.json`。布局由确定性测试脚本输入，共享工具和浏览器运行在真实应用中。测试进程仅能访问回环地址，不会向供应商报价、传图或提交。

[审图与测量摘要](receipt.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48209636037)
