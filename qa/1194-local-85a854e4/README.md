# #1194 targeted offline tests

Candidate `85a854e497610251bfe1fcb8322223fc4781b6b8`, tree `b15ccb2eb47eda43cad916ffe110d760d98d1f73`, dist `79cf7fb244216ecd8a4cd8557146669f5bcf57bb`. All 138 targeted tests passed on this exact commit, including 39 focused assertions for recovery and plan association. These cover duplicate submissions of the same saved snapshot, distinct recovery receipts racing for the same message, owner/project/branch isolation, unknown fees, stopped/refunded tasks and partial recovery. The browser separately used `fa84b472`, which adds the frozen #46 skill candidate and builds their combined frontend. [Browser proof](../1194-recovered-history-fa84b472/REPORT.md)

[Junit](1194-exact-unit.xml) · [Output](1194-exact-unit.log)
