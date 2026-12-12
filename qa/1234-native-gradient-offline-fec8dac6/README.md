# QA offline recheck of #1234 on fec8dac6

Exact tip `fec8dac6434bdf1607305ec0dc539ec96534f851`.
Tree `702d18575293098113a3431cd3a5c0062abeb9d1`.
Dist `a41783faa3bae71e5dcfcd4a735865412c30d4f1`.
Parent `63f54194529e34ccf0946a5e71f9f95aa6db171c`.

The archived replay is a scripted loopback replay. Its receipt records supplier quotes, uploads and submits as 0, and external cost 0. It was rerun offline on this tip.

The machine's `/dev/shm` is mounted noexec, so the archived script could not preload `loopback.so` from there, and `/usr/bin/chromium` is absent. The local copy of the replay script used a temp directory under `/workspace/qa-1234` and loaded the Chrome launch override that maps `/usr/bin/chromium` to `/usr/bin/google-chrome`. The successful rerun log has no preload error.

Replay result: 1 passed in 16.06s.
Export `composer-editable-hero.png` and reopened toolbar `toolbar-reopened.png` are both `36ac6a34b476abdcaf88e9d033c793ab3fc342b5ca3e5b23ed4cc73dce1289d9`, matching the archive expected hero hash.
Replay receipt: 19 editable text layers after reopen, 4 editable gradient shapes after reopen, 4 `add_shape` calls with gradient, localized edit bounds `[289, 468, 316, 495]`, source bytes retained, supplier calls 0.

Candidate gradient unit cases: 12 passed.
Candidate `tests/test_native_artboard_export_1226.py` with Chrome: 6 passed.

Parent with the candidate gradient unit tests copied in: 10 failed, 2 passed. The 2 passes are the forward cases. The 10 invalid-gradient cases were not rejected before the browser and timed out with `BrowserReplyUncertain`.
Parent linear-gradient export case: failed because the middle alpha pixel stayed 255, so the fade was not applied.

Viewed archive before/after and same-source comparison, plus the replay export and composer screenshots. Before: hard photo edge. After: four edge fades into the light background. Speaker body, text and buttons remain. A darker halo remains around the photo and is left for later shadow work.
