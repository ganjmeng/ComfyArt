# Character expression sheet from the plaza

Chromium ran the Character test originally committed as `8108d8c`. The isolated run recorded the original fixture's byte hash. The screenshots were recaptured from `a8fbfaf` and framed to show only the question, quote, and generated placeholder.

| Stage | Observed result |
| --- | --- |
| [Question](01-question.png) | Nothing initially selected. The user chooses the 16:9 expression and pose sheet. |
| [Quote](02-quote.png) | One quoted image, with no prior uploads to the mock provider or generation requests. |
| [Canvas detail](03-canvas.png) | Detail of the synthetic output. The recorded 2048×1152 dimensions came from the real canvas shape. |

The mock received an edit request at 16:9 / 2k. Chromium used a scripted LLM and the shared local WaveSpeed HTTP mock. The run incurred no real supplier costs. [Recorded requests and dimensions](evidence.json)
