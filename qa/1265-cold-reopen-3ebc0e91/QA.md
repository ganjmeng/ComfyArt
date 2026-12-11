# QA #1265 cold-reopen layer restore on 3ebc0e91

Verdict: PASS for selected B cold-reopen layer restore only. This is not #1266 slot acceptance. The PR's recorded counterexample, where deliberately writing HTML with A still loads A, is outside this sign.

Pins:
- head `3ebc0e9101fc45d6ef566407f94cf4dbdd914d2b`
- tree `d630bb24caaace85be3a99b15e8061617b97819b`
- dist `0cb30f9ce364457fe2019ba1dfae84ec100d6083`

Replay used the archived fixture `qa/1264-kurobrew-cold-selected-shape-3ebc0e91/fixture` at review-assets `7e3abd5d9d2edd24e12888c29a8627548c31c654`, mode `present`. Result: 1 passed in 14.20s. Spend $0.

Observed:
- Cold second-turn tools: get_canvas, place_html, focus.
- After cold reopen, the historical answer is B · Exposed burr, with both A and B reasons retained.
- `image_shape_id` is present only on selected B and matches the actual B canvas object. Unselected A has no `image_shape_id`.
- Reopened selected sha256 is `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498`, the archived B exposed-burr original.
- Preview asset for grinder-burr matches that B sha256. The 390px and 320px English previews show the exposed conical burr, not the closed housing.
- Supplier quote, upload, and job counts are 0.
