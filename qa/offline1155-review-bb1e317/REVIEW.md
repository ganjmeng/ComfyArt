# ACP draft review follow-up

The review of `6cc4e72` identified cross-turn receipt accounting and indistinguishable quoted rows. The two reproduction tests failed on the pre-fix checkout. The race test records a unit against the new chat guard on the old implementation.

`bb1e317` retains the original image run lease while a dispatched request finishes, settles the result in the original SQLite record, and leaves a newer turn's guard untouched. The shared quote rejects indistinguishable duplicate rows before the user confirms, and accepts a single grouped row with an explicit count. Continuing a managed ACP run when MCP is disabled now returns 403 before acquiring a lease or creating a message.

The post-review combined suite passed **270** offline tests, including 12 fake-CLI cases over local ACP/HTTP for Hermes and DeepSeek Harness. The [Chromium Start screenshot and original protocol matrix](https://github.com/ganjmeng/ComfyArt/blob/3fb099235a41817b9e393b51c547efb527352ab7/qa/offline1155-acp-6cc4e72/REPORT.md) record the shared UI on the first draft. The follow-up changes are server-side. No real supplier requests or costs.

[Pre-fix negative controls](reviewer-control-pytest.txt) · [Post-fix test run](review-fixes-pytest.txt)
