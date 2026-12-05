# Studio quote and history model visibility

Recorded in Chromium at `6c4a41d`. The scripted agent provided a model label and the app displayed it in the quote and in chat history. The test verifies DOM visibility independently of the scripted data. There were zero mock provider submissions before confirming, and one after confirming. Actual supplier calls and cost were zero.

| Assertion | Observed UI | Negative control and observed assertion |
| --- | --- | --- |
| Quoted model row | [Visible row](generic-auto-en-quote-region.png) | [Hidden row](generic-auto-en-quote-line-hidden.png) triggers “missing visible quote line”. |
| Chat history model | [Visible history label](generic-auto-en-history-region.png) | [Hidden history label](generic-auto-en-history-pill-hidden.png) triggers “missing visible chat history model pill”. |

The local negative controls temporarily apply browser-only CSS. The tests restore both elements and then complete the normal approved flow. Ten final-commit bilingual Chromium scenarios passed. [Fixture, request count and screenshot hashes](evidence.json)
