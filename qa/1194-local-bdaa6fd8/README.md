# #1194 final exact targeted checks

Candidate `bdaa6fd894ae0881b37d142ad5c9bfd41fa961ac`, tree `460ef764a931d5482d21d7a83bfa1e7d2e4b56a2`, dist `ef3cae9d0feb7a49f211e68594fe2fdbb2d6586d`. All 213 selected tests pass on this source and build. This includes 39 recovery and plan tests and the packaging test that checks the recovery label in both languages against pinned locale files.

The #46 native browser replay uses the same recovery source with the required #46 skill revision at integrated head `cc4c874c`. It covers both the refresh path and a second tab that remains open while its authenticated history updates. [Browser proof](../1194-realtime-history-cc4c874c/REPORT.md)

[Exact JUnit](1194-bdaa6fd8-unit.xml) · [Summary log](1194-bdaa6fd8-unit.log)
