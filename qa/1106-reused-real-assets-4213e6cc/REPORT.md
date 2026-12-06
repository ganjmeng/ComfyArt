# #30 原件回放与当前候选的实际画布

真实成品源 58d82ac9，复跑候选 4213e6cc，前端产物 102cf29e。原样重放四张已付款成品，对每张核对供应商原件 SHA 与本轮画布文件。完整例两次确认、四张全部落图、自检 4/4；拒外盒例两次确认、三张落图、终态点名缺外盒。两个浏览器与供应商通信均限于回环，实际新增费用 US$0。

![四张已付原件字节在最新候选的原生画布](complete/05-final-observed.png)
![保留原件的缺外盒分支](missing/05-final-observed.png)

[两路审图与实付账务](https://github.com/ganjmeng/ComfyArt/blob/1a5e8156d11b411c19f03ea62505e15e879a8571/qa/1106-real-packaging-58d82ac9/REPORT.md) · [完整回执](complete/evidence.json) · [缺外盒回执](missing/evidence.json)

## 复跑输入

运行脚本使用 `inputs/product-input.jpg` 与溯源回执记录的原 JPG。将四张实付原件分别放入 `inputs/mock-anchor.png`、`inputs/mock-outer-box.png`、`inputs/mock-label.png`、`inputs/mock-inner-tray.png`。这些名字由现有本机供应商夹具读取。将本目录的 `fixture-and-inputs.sha256` 复制为 `SHA256SUMS` 用来同时核对脚本和输入，再按 `run.sh` 的参数传入干净候选工作树、完整提交和新输出目录。源文件和出图 SHA 可在 `fixture/frozen-case.json` 核对。
