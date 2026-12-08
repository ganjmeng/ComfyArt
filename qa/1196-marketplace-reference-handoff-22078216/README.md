# #1196 marketplace references before generation

[Draft PR #1196](https://github.com/ganjmeng/ComfyArt/pull/1196) was open and merge-state clean at the baseline below. This isolated local child uses the same project reference drawer and the same composer/send flow as existing projects. It imports new first-party Agent handoffs as editable reference entries and saves the reference keys with the draft so edits survive reopening. Definitions supply labels in their own field order; the flow does not branch by skill. Old `?skill=&ref=` links were checked separately.

| Checkout | Git commit | Git tree | Tracked dist tree |
| --- | --- | --- | --- |
| Draft baseline | `bf11294ef851a16e0178cf0ef390aa4cbd656df3` | `1dae7b5ea2400f0cb13cf3087c084142e5ba5565` | `8d7dbddaf8227a6ef30a1d6fabacb7b19898e585` |
| Candidate | `22078216d1b358fa172a6f1ca838ce940eb1a7e8` | `9071240c584bcf14124314145bf34e43d5fb976c` | `17a5f5b13544c17cf9b08c76a01599a3448fdc1b` |

## Browser evidence

The test starts at the actual marketplace Motion Poster skill form using the first-to-last-frame template. It uploads the two test originals in reverse field order. The draft and drawer follow the form's order, final frame then first frame. After the final-frame note is edited and the project is reopened, the explicit composer send includes the updated role, the same two original digests and the matching `loose:0`, `loose:1` identifiers. The two local uploads happen once each. The canvas remains empty, and entry and reopen trigger zero automatic sends. Supplier prices, submissions and spend are zero.

| Draft before fix | Candidate on entry | Candidate after reopening |
| --- | --- | --- |
| ![Both attachments present but drawer absent](01-bf11294e-marketplace-entry.png) | ![Drawer offers the two references](02-22078216-marketplace-entry.png) | ![Reopened drawer retains the edited final-frame role](03-22078216-drawer-after-reopen.png) |

[Structured receipt](marketplace-reference-evidence.json) · [Baseline failure](baseline-chromium.xml) · [Nine Chromium passes](candidate-chromium.xml) · [89 focused unit passes](candidate-unit.xml)

The baseline fails at the missing project reference drawer after both attachments appear in the composer. The candidate suite includes this new case, prior project reference ordering and old-link restore. The real marketplace transition was exercised with desktop Chromium. The separate picked-skill route on Home is covered by source/unit checks; an additional browser case for that entry is outside this evidence. This is a reference-preparation interaction regression, before media generation.

## Re-run in a checkout

Run the candidate with its prebuilt `dist`, the Python dependencies for the repo tests, system Chromium at `/usr/bin/chromium` and `cc`. The fixture starts from an empty environment and restricts networking to loopback. Use a fresh artifact directory. If Playwright or pytest is installed outside the configured Python environment, set `BOARD_TEST_PYTHONPATH` accordingly.

```bash
BOARD_LOOPBACK_C="$PWD/fixture/loopback.c" \
  bash fixture/reference-run.sh /path/to/candidate /tmp/1196-marketplace-replay \
  tests/test_e2e_marketplace_project_references.py \
  tests/test_e2e_project_reference_order_1196.py \
  tests/test_e2e_skill_link_restore_725.py
```

For the red comparison, copy only the candidate's `tests/test_e2e_marketplace_project_references.py` into a disposable baseline checkout and run that test against the baseline's committed `dist`. The test's local fixture images are generated in its temporary directory.
