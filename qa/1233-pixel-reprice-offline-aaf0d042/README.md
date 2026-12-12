# QA offline recheck of #1233 at aaf0d042

Exact tip `aaf0d042e1e3bf4aca6222f4c2ee6e4ab40db7f2`.
Tree `7ae8f55f3db36a71d91d707b84643f20eef24d9a`.
Dist `c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da`.
Parent of the tip is `199f082d898d52fa300bf9e27602625e74fe4850`.
Baseline before the pixel branch is `5688c56103d6388a81ae0fdb6419568218dfa175`.

The named archive `qa/1226-sona-same-source-paid-comparison/` contains only the two comparison images. It was not rerun. No real WaveSpeed call and no new payment.

## Result

QA PASS for the approved pixel-sized single-reference reprice.

Candidate `tests/test_local_native_content_quote.py`: 20 passed.
The same candidate test file copied onto baseline `5688c561`: 7 failed, 13 passed. The failures are the pixel-dimensions protected cases: stable, higher-price, higher-price-start, changed-reference, changed-model, mapped-tier-drift, unowned. The stable pixel case submitted `bytedance/seedream-v5.0-pro/edit` instead of the approved `openai/gpt-image-2.6-flare/edit`.
The same candidate test file copied onto `199f082d`: 1 failed, 19 passed. The failure is `pixel-dimensions-ordinary-quote`, which submitted Flare instead of leaving the ordinary quote on Seedream.

Candidate placement and external quote regressions: 57 passed.
Candidate directed set including quote match and explicit quote: 89 passed.
Meta placement on candidate and on `199f082d`: 12 passed each.

## Screenshots viewed

`sona-same-source-paid.jpg` SHA-256 `941a040dc8af517aabf4444d0a8de80c96a0716b93e835a2dd634fb16d2fd1a6`.
Left Lovart 2048×1152, title 「小而无声处，听见全部」. Right ComfyArt 2560×1440, 「SONA Mini 2」 and 「让声音，环绕桌面。」, same speaker on the right, product identity, three selling points, bilingual navigation, and two buttons remain. At 640 px the Lovart primary button and selling-point numbers are stronger. That hierarchy gap is left to later layers and is not a failure of this reprice layer.
`lovart-canvas.jpg` SHA-256 `71d06b82e30735db7926d8bf90c290dfd4757d16630597d8f2749069985fbec0` shows the same Lovart 16:9 hero on the canvas, labeled 2048 × 1152.
