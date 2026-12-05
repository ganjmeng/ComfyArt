# Shared size-lock batch audit

ComfyArt PR #1134 at `fb357f7ee4ce8997a95970c3fad7629bef043ac3`. This checks the shared WaveSpeed polling path with local PNG fixtures, independent of the PPT skill's visual acceptance. No supplier calls or charges occurred.

The mocked task returns three outputs. A 1664×2224 image and an 1800×2400 image can both fit the 1536×2048 lock. The smaller 768×1024 image is delivered byte-for-byte and carries the size notice. Before the fix, encountering the smaller image prevented the remaining outputs from being audited. The regression checks both `[A, small, B]` and `[small, B, A]`; each batch uses one submit and produces the same per-image outcomes in either order. [Measured files](evidence.json)

![Measured images saved by both batch-order tests](batch-audit.png)

A PNG with readable headers and incomplete image data also produces the unreadable-size notice when the crop cannot decode it. The already-matching fast path retains its existing behavior. The five-file offline regression suite passed 358 tests.
