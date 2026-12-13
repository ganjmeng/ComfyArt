# Fabric collage · #1215 · 2fd06903

Use the frozen UTF-8 brief in brief.zh.txt and no source images. Use the fabric-collage instruction from src/skills.ts and the existing craft preset. The only repository source change is natural-language direction. No app route, hook or per-skill controller was added.

The test adapter supplies instruction, preset and brief directly to DeepSeek via WaveSpeed, then sends the resulting prompt to the repository's WaveSpeed submit/poll implementation for one Flare image at 1k square. No external reference inputs. This tests the instruction with a real planner and image model, not an autonomous in-app turn or billing UX. Each generated PNG is archived as received. The Lovart general Agent control is still absent. No identity or aesthetic parity claim.

- Root original.png is a prior direction trial: side props intact, book shifted left, approximate box area 45.5%. Its plan uses the earlier wording.
- second/ is the unassisted candidate. Both props complete, centered, larger weave detail. Cover roughly 46% by its bounding box. Still short of roughly 60%.
- reviewed/ uses identical skill, preset and brief, with one extra critique after viewing both attempts. It explicitly requested a 70% by 86% silhouette, 7% vertical margins and smaller vertical tools on opposing sides. Do not score this as a first-turn result.
- Each submission was quoted USD 0.045. The three recorded text plans include usage. An earlier truncated planning response was discarded before submitting any image and has no stored usage. Totals are not a wallet reconciliation.

The two candidate PNGs are imported independently with the normal canvas file control into local isolated projects. Quit Chromium, launch fresh, check source bytes, target the image at 1024 and 320 display pixels, then Download and compare SHA-256 and RGBA bytes. test_cold.py and wire-runner.py record the procedure. This stage runs without supplier requests. It does not exercise native generation in Composer.

Measure axis-aligned visible cover extents at 1× excluding shadow. Width times height divided by canvas area is a rough upper bound on surface coverage. Also check title spelling, fiber structures, seams and prop margins before accepting.

Reviewed output remains under target. Approximate outer extent x=200–815, y=80–919, or 49% of frame. Both props are inside the frame and lettering reads THREAD & WOOL. Preserve this as a regression sample rather than accepting the composition target.
