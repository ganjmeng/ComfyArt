# #1228 原生画布文字更新

在同一条公共 MCP 路径中，基线对图片改字和混合批次均返回成功，混合批次改变了已存在的文字和图片位置。修正版在更新前校验全批次。图片改字和图片字体请求均返回明确错误，拒绝后画板、文字和图片的完整记录相同。

正常文字更新仍使用原图层 ID，并保留新字号、字重和颜色。重开后图片文件的 SHA-256 与导入时一致。真实 SONA 场景复用了已归档的生成原图，本轮浏览器回放的供应商提交和新增费用均为零。

| 证据 | 原来 | 批次结束后 | 正常编辑后重开 |
| --- | --- | --- | --- |
| 基线英文合成夹具 | [截图](baseline-en/original-editable-copy.jpg) | [截图](baseline-en/after-invalid-batch.jpg) | |
| 基线中文合成夹具 | [截图](baseline-zh/original-editable-copy.jpg) | [截图](baseline-zh/after-invalid-batch.jpg) | |
| 候选英文合成夹具 | [截图](candidate-en/original-editable-copy.jpg) | [截图](candidate-en/after-invalid-batch.jpg) | [截图](candidate-en/editable-copy-reopened.jpg) |
| 候选中文合成夹具 | [截图](candidate-zh/original-editable-copy.jpg) | [截图](candidate-zh/after-invalid-batch.jpg) | [截图](candidate-zh/editable-copy-reopened.jpg) |
| 候选英文 SONA 实图 | [截图](candidate-sona-en/original-editable-copy.jpg) | [截图](candidate-sona-en/after-invalid-batch.jpg) | [截图](candidate-sona-en/editable-copy-reopened.jpg) |

老的 #1228 补丁在这里叠到当前导出基线，并补了字体意图的批次预校验。两次相同依赖构建得到相同产物。运行统计、源码锁定和截图哈希见 [运行回执](receipt.json) 与 [SHA-256](SHA256SUMS)。

在收据所列的干净 Git 检出上运行下列命令。需要项目的 Python 测试依赖和 Chromium，脚本会核对精确源码树及 dist。默认夹具会创建一张合成 PNG；复用已存档图片时可传递 `COMFYART_TEXT_TARGET_IMAGE`。基线验证器要求复现失败，候选验证器要求通过。运行生成的浏览器日志和 JUnit 留在指定输出目录。

```bash
bash fixture/replay.sh /path/to/ComfyArt baseline zh /tmp/text-baseline-zh
bash fixture/replay.sh /path/to/ComfyArt candidate en /tmp/text-candidate-en
```

野白真图在组合候选上另跑 1/1。共享文字层实改、复原和冷重开通过，1536×2048 下载仍为 `4677e12d2526415cd1d58f061e912182188829484c0a40d181bec0417e02678f`。 [野白原生回执](yebai-combined/receipt.json) · [组合 SHA 与 Gate pins](gate-pins.json) · [GitHub 正式 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48282690794)
