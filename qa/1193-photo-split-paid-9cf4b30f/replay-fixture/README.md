# 两次批准后的终态回放

使用 6ef34f3d 的干净检出和当前 review-assets 归档。以归档的两张 WaveSpeed 原件作为本地供应商响应，外部请求被禁用。启动场景验证正确记 2/2，海报失败场景保留源图并点名缺项，取消场景验证第二张没有提交或上传。每个场景使用一个新的输出目录。

```sh
bash run-paid.sh /path/to/ComfyArt /path/to/review-assets /tmp/photo-split-replay-start start
bash run-paid.sh /path/to/ComfyArt /path/to/review-assets /tmp/photo-split-replay-missing missing
bash run-paid.sh /path/to/ComfyArt /path/to/review-assets /tmp/photo-split-replay-cancel cancel
```

REPLAY_PYTHON、REPLAY_CHROMIUM 和 REPLAY_PYTHONPATH 可指定依赖环境。PHOTO_SPLIT_LOVART_ROOT 可单独指向 Lovart 简报与实答记录。此处的报价与提交来自本地供应商，仅用于验证原生行为。 [历史实付回执](../receipt.json)
