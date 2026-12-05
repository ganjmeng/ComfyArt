# WaveSpeed timeout details on the canvas

Same Chinese point-edit brief and local Chromium fixture for both captures. WaveSpeed was simulated on localhost, with zero real provider requests and zero actual charges.

| Capture | Code | Observed behavior |
| --- | --- | --- |
| [Before](before.png) | `84de8f33` | The terminal timeout displays a generic retry suggestion. |
| [After](after.png) | `f7639f2` | The terminal timeout shows the possible charge, the duplicate-charge warning and task ID `task2`. |

The fixture returned `processing` beyond the local wait threshold before issuing a terminal timeout. Both the zero-charge and possible-charge regressions verified a single edit submission. The simulated history amount in the pictured run was US$0.039. The UI rounded it to approximately US$0.04.

[Captured structured fields and visible strings](after.json) · [Independent #990 baseline reproduction](terminal-timeout-repro.json)
