# #1228 与 #1259 的联合原生回放

精确候选 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679`，tree `d5e3ace85cdf2da84a95cdda01882d93d053fec1`，dist `654de56285c3c2e002c545ac6ef3687eec26a50c`。一个真实 Chromium 场景、同一项目的三次 Composer 请求全部按各自契约通过回归。确定性规划调用走本机回环。画布、工具执行、文件版本、自检、存档与冷重开下载由真实应用处理。无媒体供应商请求和费用。[JUnit](browser.xml) · [工具与终态回执](receipt.json)

初始画面在两张实际原生画板上恢复。SONA 重建归档原生文字和图层、使用历史实付照片，恢复批准的局部投影处理。野白 B 使用真实归档竖封作为图层。首次 1280×720、1536×2048 的 PNG 均与各自归档逐字节一致。[固定输入](archive-inputs.json) · [两张初稿](screens/before-mixed.jpg)

| 同一历史的 Composer 测试 | 实际结果 |
| --- | --- |
| 同批含可编辑 SONA 文字和错误栅格文字目标 | `update_shapes` 返回错误。两张画板的可编辑记录、内容版本和已核验 PNG 均保留，两份原生导出继续计入交付。 |
| 正确修改 SONA 文字，提交本轮较早的导出 | 只有该文字层发生变化。旧 SONA 回执标为过期，野白仍有效，交付仅 1/2。Composer 抑制完成句。 |
| 同样文字改动后，按对应 ID 把 SONA 重导为 1280×720 | 两个目标都通过，野白在这轮只导出一次，旧 SONA PNG 仍可按原链接逐字节读到，当前 SONA 是新文件。 |

![实际浏览器里，修改后仅一张导出有效，旧 SONA 回执未被接受](screens/edited-stale-terminal.jpg)

![正确重导 SONA 后，两份交付均有效](screens/edited-and-reexported-terminal.jpg)

冷重开后确认加载遮罩已消失，两张画板图片解码且可见，原始资源字节、编辑记录和内容版本均通过核对。逐个选中画板，从真实顶部「导出」入口下载 1× PNG。SONA 编辑版 `5028aa4493ee50ece0864b26a649048aa0d5ab19b5210c1eaddac8e1e1571df9` 和不变的野白 `ca482af292805fd57f5305959a0730b2c44e9092ea227a33042fee896d2c32b9`，都与此前 MCP 导出逐字节一致。[冷重开两板](screens/cold-reopened-native.jpg) · [SONA 下载选项](screens/cold-sona-toolbar.jpg) · [野白下载选项](screens/cold-yebai-toolbar.jpg)

## 复跑

需要现有 Chromium QA 环境和固定候选可被本机 Git 对象访问。根据输入索引准备四个本地归档。脚本在 `/dev/shm` 中建立隔离检出和输出暂存，只开放回环，本目录不重复存放图片原件或冷下载 PNG。

```bash
YEBAI_ARCHIVED_PNG=/path/to/yebai-cover-1x.png \
SONA_ARCHIVED_PNG=/path/to/sona-after-1x.png \
SONA_SOURCE_PHOTO=/path/to/supplier-anchor.png \
SONA_SCENE_PROOF=/path/to/neutral/delivery-proof.json \
  bash fixture/run-exact.sh /path/to/ComfyArt-or-bare-git-dir \
  f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679 candidate /tmp/1228-1259-joint
```
