# Type at Size

This optional external skill checks lettering at the intended viewing size. It uses the shared canvas tools. No paid generation, uploads to a model or new runtime handlers are needed.

1. Import [SKILL.md](SKILL.md) from the skill library. To test ZIP import separately, zip the folder with this file at its root and use a fresh profile.
2. Put a clean background and its typeset draft on the canvas. Attach both with their roles. Supply the approved wording, final dimensions, crop in source pixels, smallest display width and safe bounds. State whether you want a review or an editable revision.
3. For a repeatable example, use a 2560 × 1440 draft. Inspect a 1546 × 423 window starting at (507, 508) at 320 px wide, then the entire draft at 1024 px wide. Verify the returned sizes. Record which words or punctuation require the brief to decipher. Check brand recognition separately from reading the title.
4. For a requested revision, keep the original intact. Confirm that every text layer remains editable. Compare the same two views. Export at 1×, save and reopen in a fresh browser. Compare decoded pixels with the initial export. Hide the text to verify the underlying artwork, restore it, and verify the export again.

A crop simulation cannot verify the live platform. The example dimensions are test inputs only. Never infer a reader's experience from a font size or a successful bounds check alone.
