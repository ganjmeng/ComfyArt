# Local + external placement compatibility

The exact external base is `656a5e3007051325d870bd822ac6752e4fb2102f` with tree `5a46fd8f5920330603eb260f56447fa7335aa314` and dist `074810d8df6fdd7c71e2fa8a53056cb38482fa37`. The incoming Local changes are the diff from `b9cce65e605a0b3cd7f5713fdb0a620db4639a17` through `9b3b88ea664cfcb3a649e8c5884c6e42bfa1f5ac` and `2d1b43ad7e84f2761e96c96e3f485001d664bac6`. The automatic index trial conflicted in three files. [Pins](pins) · [Unmerged index](unmerged)

| Path | Conflict resolution |
| --- | --- |
| [bot/local_llm.py](local_llm.py.conflicts) | Combine stage and video preparation arguments. Retain explicit confirmation, strict re-open, missing video source results, video admission and provider handoffs. Only eligible placement items reach pricing, approval and dispatch. Keep the aggregate’s `completed=False` default for synthetic refusals and `completed=True` for a successful Start. Preserve protected reference proof, fresh quote, repricing and user/private failure text paths. |
| [bot/skill_output.py](skill_output.py.conflicts) | Keep one shared latest ordinary Ask parser and one direct-aspect parser. Require an answered question or one affirmative final/general user instruction with a supported ratio, or a standalone recognized option label. A mentioned ratio in descriptive or negated text no longer authorizes external placement. |
| [tests/test_product_packaging_flow.py](test_product_packaging_flow.py.conflicts) | Keep the verified #1098 catalog pin from the external base. Recompute the combined output contract hash. |

`tests/test_meta_ads_creative_director_911.py` applies cleanly. The combination keeps existing external handler scope and includes no dist or schema changes. Existing paid handoff ownership and last-step provider checks remain in the external implementation. The new Local checks cover the placement state before pricing, card approval and dispatch. This trial did not add a new placement-state callback inside the independent supplier handoff or its price preparation.

The disposable composition passed both replay groups without editing test assertions. The Local group passed 202 cases, including the 10 HTTP authority controls and adjacent refund/retry and packaging cases. The external group passed all 124 existing plan, placement, content, protected reference, price, and retry cases. The browser bundle is the external one above. This test only inspected and exercised the temporary source combination, with zero external traffic and no billed calls. The HTTP runs used a transient source tree. The separate browser composition below pins its tree for replay. [Local JUnit](local/results.xml) · [External JUnit](external/results.xml) · [Combined file hashes](combined-sha256)

Run `bash test.sh` in the original Cloud workspace. The script reads committed objects, creates a /dev/shm tree, resolves only the recorded hunks and runs both groups with the loopback-only interposer. The separately validated standalone Chromium runs for Local and external candidates predate this temporary combination.

## Exact browser composition

The immutable local browser candidate is `0af27ddd9a7f0f7c6eadaa33a79cb7706d62490c` with tree `dda1c9459a8b83e7dba242140707c7331dfeea55`. The four-file patch, applied with `git apply --cached` on the exact external parent, produced this same tree in a separate index. `seal-browser-pin.sh` recreates the pin without updating a ref. Provide alternate repository paths through `PLACEMENT_COMPAT_EXTERNAL` and `PLACEMENT_COMPAT_LOCAL` as needed. [Browser pins](browser.pins) · [Patch](combined-from-656a.patch) · [Patch application pins](patch-apply.pins)

Using that exact immutable candidate, external Chromium passed 6/6 covering equal price, cancel, supplier price rise, changed reference, reselected placement and unknown supplier outcome. The independent #1098 shared behavior checks passed 82/82 with the same four source hashes and dist, including five Chromium cases. [External browser JUnit](chromium-external/browser.xml) · [#1098 JUnit](video-verified/results.xml)

The old Local Chromium fixture expected one provider price call per plan row. Both the exact external base and the exact composition hit the same old assertion in two full-stage cases. The shared base already checks the anchor price again immediately before handing off to the supplier, so the price count goes from two to three before board review. The amended fixture explicitly requires the price sequence `1:1, 1:1, 16:9, 4:5`, four US$0.09 mock quotes, identical anchor model and mapped size for its refreshed quote and first POST, exactly two UI Starts and two mock POSTs. It downloads the two placed image originals. The 4:5 final quote retains both references and is cancelled, with no third POST. Both full-stage cases and the unchanged mixed-batch and stale-approval cases passed, 5/5 in 26.96s. [External-base old Local control](chromium-656a-original/native.xml) · [Combined old Local control](chromium-local/native.xml) · [Combined Local JUnit](chromium-local-verified/native.xml) · [Stage and cancellation receipt](chromium-local-verified/stages/receipt.json)

![Local browser board review after two approved generations](chromium-local-verified/stages/staged-board-and-review.jpg)

![External browser rejects a mid-confirmation price increase](chromium-external/raise/03-after-user-decision.png)

## Replay the browsers

Run `bash seal-browser-pin.sh` after setting the two candidate checkout paths if necessary. The sources and served dist must be present in those Git object stores. The browser scripts use system Chromium and the original loopback fixtures. The Local phase replay accepts asset roots via `META_ASSETS` and `META_ANCHOR` as documented in the [Draft evidence](https://github.com/ganjmeng/ComfyArt/pull/1223).

```bash
META_REPO="$PWD/browser-candidate" META_HEAD=0af27ddd9a7f0f7c6eadaa33a79cb7706d62490c \
META_OUT=/tmp/placement-local META_ASPECT_PRICE=1 META_EXPECT_DEFERRED=1 \
META_EXPECT_SCOPE_GUARD=1 META_EXPECT_BOUND_LEAK=1 META_EXPECT_PROVIDER_REPRICE=1 META_ORIGINAL=0 \
bash chromium-fixtures/local/run.sh tests/test_meta_mixed_answer_native.py

bash chromium-fixtures/external/replay.sh "$PWD/browser-candidate" \
  0af27ddd9a7f0f7c6eadaa33a79cb7706d62490c /tmp/placement-external

bash replay-video.sh /path/to/external-checkout /path/to/local-checkout /tmp/placement-video
```

For the old assertion, substitute `chromium-fixtures/local-original/run.sh` and add `-k test_meta_placement_native`. Both the external base and combined pin produce the same two failed old counts. Real supplier calls and spend were zero across all replays.
