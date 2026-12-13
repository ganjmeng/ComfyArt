# #1166 upscale tier through the #1169 Home panel

The Home panel's 忠于原图 mode was exercised on both production bundles in isolated Chromium sessions with the same two PNG fixtures. Each press of 立即使用 sent one HTTP POST to the local WaveSpeed mock for wavespeed-ai/image-upscaler with only image and target_resolution. No live model was invoked. These checks verify the requested tier, leaving provider output dimensions untested.

| Source | Panel | 9db92755 HTTP | c5a469ba HTTP |
| --- | --- | --- | --- |
| 512×512 | 2K 2048×2048 | 4k | 2k |
| 512×512 | 4K 4096×4096 | 2k | 4k |
| 512×512 | 8K 8192×8192 | 2k | 8k |
| 1024×768 | 2K 2048×1536 | 2k | 2k |
| 1024×768 | 4K 4096×3072 | 4k | 4k |
| 1024×768 | 8K 8192×6144 | 2k | 8k |

The original implementation mapped a 4× scale factor to the 4K tier. Consequently, the landscape 4K case already passed on the baseline. The square 4K case failed. The candidate passes all six cases. For each input the 4K screenshot matches its baseline byte for byte.

[Before, 1024×768](before/upscale-4k-landscape-zh-light.png) · [After, 1024×768](after/upscale-4k-landscape-zh-light.png) · [Before, 512×512](before/upscale-4k-zh-light.png) · [After, 512×512](after/upscale-4k-zh-light.png) · [All 12 requests](receipt.json)

Run bash run.sh and python verify.py in this workspace with loopback available. run.sh archives each pinned revision into /dev/shm, takes the same test file from the candidate for both runs, and applies test.patch for the additional source. Only the test file changes. Each pins.txt records the commit, root tree, dist tree and patched test blob. The receipt includes the SHA-256 of each upload fixture and screenshot. Baseline failures are intentional. Both runs emit the same pytest dependency deprecation warning.
