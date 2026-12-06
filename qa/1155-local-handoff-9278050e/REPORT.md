# #1189 Local paid handoff and supplier Usage

The starting source was `7c204f10de1355423ac9beb770916ebf20864035`, stacked on #1156 `d019c13eef1d6232b635e0b1fea8e3dea8e8d439`. Both local changes keep the same frontend tree `31189d7d05f9858db888eb39f93776bfb92dfe96`.

| Candidate | Finding and verification |
| --- | --- |
| `7c204f10` | The installed Replicate route could submit after the Local turn stopped during pricing. A stop observed before the backup still permitted its simulated POST. A Replicate 503 without a backup was reported as a refusal instead of an uncertain submission. [Baseline matrix](route-red.log) |
| `87a1d56bee8fc36521cf53032d6b6d69645e9251` | Both Replicate and WaveSpeed pass the same live command check immediately before handing over the paid request. Stop before the primary yields zero mock supplier calls. Stop after the primary refusal blocks the backup. An explicit eligible refusal permits the one configured backup while an ambiguous response preserves possible billing. [Six controls](route-green.log) · [82 adjacent checks](route-loopback.log) |
| `87a1d56b` price baseline | Under an accepted WaveSpeed task, the configured-primary pricing wrapper wrote US$0.07 instead of WaveSpeed's US$0.04 after fallback. Changing the configured supplier during the WaveSpeed response removed the linked quote entirely. [Price baseline](price-red.log) |
| `9278050e1493221e6216ab9c12b72f4b07ba58c1` | The submitted WaveSpeed model supplies one native quote to linked Local Usage and the generation ledger. Both route cases retain US$0.04, exact zero remains valid, and an unpriced supplier leaves the original admission estimate. [10 targeted checks](price-green.log) · [108 combined checks](combined-loopback.log) |

The configured route and supplier attribution controls exercise the HTTP handlers, configured routes, SQLite and generation ledger with supplier transports replaced in memory. The adjacent HTTP checks used `loopback_only.py`. No external provider requests or costs occurred. Both commits are backend and test changes. The historical-media Chromium evidence at `0e1b490f20d53bd2013f84d0def14799849d2408` verifies the original happy path. It is independent of these server-only regression tests.
