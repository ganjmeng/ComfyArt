# PPT cover contract gate

The official offline gate on `5d94975` exited 1. TypeScript and build passed. Unit collection reached 6,538 cases, with 6,433 passing. Three failures affected the restored 16:9 cover contract. Four SVG isolation or preview failures reproduced on main `84de8f33`. Chromium file URL policy blocked 67 unit cases and one required an unavailable Google Chrome channel. Thirty were skipped.

E2E collected 214 cases, with 198 passing, 12 failing and four errors from the file URL policy. The 12 failures concerned thumbnail paths, motion-poster video playback, plaza cards, a Yingzao example and an English quote-card layout. They have not all been compared against main.

`612eb47` removed the reserved template wording, synchronized the legacy 3:4 test with Issue #1133 and rebuilt the frontend. The three checks pass at the new SHA with the gate flag, and 11 focused test files passed 1,128 cases. The full gate on the new SHA and real cover typography/image comparison remain pending.

[AURA·K same-brief mock question and quote](https://github.com/ganjmeng/ComfyArt/blob/ee9933fa133fe6df9f113eaef87d89c9e58ed536/qa/offline1133-cover-32d407a/REPORT.md) · [Three corrected checks](contract-fix-three-failures.log) · [Focused suite](contract-fix-targeted.log) · [Main SVG control](main-84de8f33-svg.log) · [Main browser policy control](main-84de8f33-browser-policy.log)
