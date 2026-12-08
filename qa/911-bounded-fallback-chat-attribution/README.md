# Chat preview after switching generation models

The same local Chromium case runs against the old and updated frontend. Sunburst fails, the user switches to Flare and accepts the new quote, and the canvas receives one 768 × 544 image. The images below are lossless crops of the chat pane from the original screenshots.

| Before | After |
| --- | --- |
| ![The preview appears beneath Sunburst, before the switch confirmation](before-chat.png) | ![The preview appears beneath Flare, after the switch confirmation](after-chat.png) |

The baseline browser assertion failed as expected. The candidate marked Sunburst failed, put the sole preview below Flare, and used the same original image as the canvas. Its SHA-256 is `75d879fb8a7b7d0e4ad9532dd5d5f408b998ff805f3d14cd94cd921f29126d22`. The reprice and changed-source controls stopped before the backup submit and showed no result preview. The fixture used synthetic local transport and recorded zero external provider requests and zero supplier charges. [Sanitized receipt](receipt.json)

| Revision | Commit | Tree | Frontend |
| --- | --- | --- | --- |
| Before | `25c23987d68ad05931db4abc69839de7faf452e0` | `d027cd4cd5600db9660d12a72270e5af93f0b574` | `59c838c41caff245fa4fcaefdf75d43fe53c0c92` |
| After | `2cfcd5d25a317514b172cef909010c1a451764cf` | `191718bead2a3f6acb24fcdfff0d6eccd3224560` | `2596fc79cf66284b568688ebbb6df51a72150cae` |

The candidate passed all three browser cases, four Node tests, 30 focused Python checks, and frontend typecheck. Two offline builds produced the same Git tree.

## Replay

Use separate checkouts at the pinned revisions, with the corresponding tracked frontend assets present. The wrapper requires Linux, Chromium, a C compiler, Python with the repository's test dependencies and Playwright, and a writable `/dev/shm`. No account or provider key is needed.

```bash
export MASK_QA_PYTHON=/path/to/venv/bin/python
export MASK_QA_CHROMIUM=/usr/bin/chromium
bash fixture/run.sh /path/to/before /path/to/new-before-result -k start
bash fixture/run.sh /path/to/after /path/to/new-after-result
sha256sum -c SHA256SUMS
```

The baseline returns a failing test exit code at the preview ownership assertion. The candidate passes all three cases. The launcher uses an empty environment, restricts sockets to loopback, and blocks external browser HTTP requests. For a Playwright installation outside the test Python environment, set `MASK_QA_PYTHONPATH` to that package directory.
