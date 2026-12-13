# #1213 native grip readability replay

The unrepacked `naive-grip-readability.zip` was imported from the Skills wall and invoked through Composer with the archived paid original from Reference. The original was preserved byte for byte. The scripted local planner read the installed Skill, recipe, and contours, then used the actual app's shared native tools. The isolated Chromium replay succeeded in 13.69 seconds and made zero provider quotes, submissions, or spend.

After Chromium closed, a fresh Chromium process reopened the saved project. The three independent contour paths retained their persisted geometry, stroke widths and editability. Initial native export, cold-reopen MCP export, and the clicked toolbar 1× export delivered byte-identical 1024×1024 PNGs, SHA-256 `626b613d1e6d769ff2c12ec675526b1d4ac6ab1c531f0312fcf3b26d49a96b6e`. Composer's terminal self-check passed with one exported artboard, zero generated images, and zero missing artifacts. A pre-contour export was captured as the QA pixel control.

The native full-size revision changed 496 pixels against the ratio-only control, all within the hand patch. The title, cup, and near hand were unchanged at the original size. Compared with the previous native grip study, the smaller width renders showed 8 → 14 dark far-hand pixels at 320 px and 11 → 21 at 390 px. The number of columns with a paper gap between the forearms stayed at six at 320 px and increased from nine to ten at 390 px. The far hand remains difficult to distinguish at a glance at 320 px. Hold thumbnail visual acceptance. Same-brief Lovart output is still absent from this evidence.

The app archive uses parent `3b3a9501` and the candidate's sole patched source blob, with the GitHub-verified candidate tree and the parent-identical dist recorded in [pins.txt](pins.txt). The first, sandbox-only attempt could not create a loopback socket. The successful retry used local socket permission, an isolated user directory, a compiled loopback-only network guard, and browser request routing. No repository or remote service was modified.

- [Fresh Chromium artboard screenshot](cold-native-artboard.png)
- [1× exported PNG](native-grip-1024.png)
- [320 px previous native vs. latest native](previous-vs-latest-320.png) and [390 px](previous-vs-latest-390.png)
- [Native receipt](receipt.json), [thumbnail measurements](native-thumbnail-measurements.json), and [test log](browser.log)
