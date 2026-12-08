# #1222 手动画布的未过期报价复核

用相同生产浏览器构建 `2596fc79cf66284b568688ebbb6df51a72150cae` 比较直接父提交 `0011b08bb0e8855cb116556832fff884124d45bb` 和候选 `c95319c15af86c12fdcdd1a4a515a290539a73d5`。真实 Chromium 从画布底栏打开 Studio 图像生成，手动选用 `openai/gpt-image-2.6-flare/text-to-image`，提交同一英文测试提示词，零参考。缓存保留原样，上游分别返回原价、涨价和降价。定价与提交都由本机供应商模拟服务接收，实际供应商请求及费用为 0。

![手动画布显示 75 积分初次报价](proof/01-original-75.jpg)

![旧价确认遇到涨价，原生弹窗改报 120 积分](proof/02-refreshed-120.jpg)

![取消 120 积分更新报价后，画布没有生成图](proof/03-cancelled.jpg)

| 场景 | 浏览器 `/wavespeed/run` | 确认后上游精确报价 | 模拟上传 / 生成提交 |
| --- | --- | --- | --- |
| `0011b08b`，涨价为 US$1.20 | 以旧许可 US$0.75 返回 200 | 无，只有初始逻辑报价 US$0.75 | 0 / 1 |
| `c95319c1`，涨价为 US$1.20 | 带 US$0.75 确认后返回 409，新卡显示 120 积分，取消 | US$1.20，输入含最终提示词与实际规格 | 0 / 0 |
| `c95319c1`，原价 US$0.75 | 以旧许可 US$0.75 返回 200 | US$0.75，报价输入与提交 JSON 全部相同 | 0 / 1 |
| `c95319c1`，降价为 US$0.65 | 以旧许可 US$0.75 返回 200 | US$0.65，报价输入与提交 JSON 全部相同 | 0 / 1 |

旧费用卡仍有效时，测试把本机上游价格从 US$0.75 改成 US$1.20。首个确认回执约在抓取 75 积分卡截图后 0.06 秒返回，逻辑缓存 TTL 为 300 秒。基线使用缓存继续提交。候选仅在取得最终 payload 后重新询价，供应商得到真实提示词、1:1、1K、中等质量。取消新版报价后总浏览器 `/run` 请求保持两条，画布没有生成图。候选 Chromium 三项均过，原始退出码 0。基线以同一断言复现失败，原始退出码 1。

## 复跑

Linux 上准备包含两个提交的 ComfyArt Git 检出、仓库测试依赖、Chromium 和 C 编译器。项目、浏览器缓存、原始运行文件均在 `/dev/shm` 临时展开。可设置 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH`、`COMFYART_QA_CHROMIUM` 以复用本机依赖。

```bash
bash run-proof.sh /path/to/ComfyArt c95319c15af86c12fdcdd1a4a515a290539a73d5 /path/to/new-candidate-output
bash run-proof.sh /path/to/ComfyArt 0011b08bb0e8855cb116556832fff884124d45bb /path/to/new-baseline-output -k rise
```

`proof` 保留回执、截图和 JUnit；`sha256sum -c SHA256SUMS` 核验回放脚本及证据。
