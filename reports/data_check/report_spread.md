# LANL spread tree prototype (Q4)

2026-12-09 23:43

| Check | Result | Status | Action |
|---|---|---|---|
| S1 red team steps among the edges | 735/749 (98.1%) | PASS |  |
| S1 remote logons of people | 100,879,723 | INFO |  |
| S2 labelled target hosts | 301 in total, 296 reached from C17693 in the labels | INFO |  |
| S3 1 hop | 395 hosts (hop 1: 395); labelled targets found 291/301 (96.7%), 290/296 of C17693's, 289 no later than their label (per hop: 1: 291); outside the labels 104; other source hosts reached: none | INFO |  |
| S3 1 hop, look back 9 h | 395 hosts (hop 1: 395); labelled targets found 291/301 (96.7%), 290/296 of C17693's, 289 no later than their label (per hop: 1: 291); outside the labels 104; other source hosts reached: none | INFO |  |
| S3 2 hops, 24 h | 517 hosts (hop 1: 395, hop 2: 122); labelled targets found 293/301 (97.3%), 290/296 of C17693's, 291 no later than their label (per hop: 1: 291, 2: 2); outside the labels 224; other source hosts reached: none | INFO |  |
| S3 2 hops, 24 h, new edges | 413 hosts (hop 1: 395, hop 2: 18); labelled targets found 293/301 (97.3%), 290/296 of C17693's, 291 no later than their label (per hop: 1: 291, 2: 2); outside the labels 120; other source hosts reached: none | INFO |  |
| S3 3 hops, 24 h, new edges | 413 hosts (hop 1: 395, hop 2: 18); labelled targets found 293/301 (97.3%), 290/296 of C17693's, 291 no later than their label (per hop: 1: 291, 2: 2); outside the labels 120; other source hosts reached: none | INFO |  |
| S4 most labelled targets found | 2 hops, 24 h: 97.3% with 517 hosts in the tree | INFO | hosts found outside the labels go to the manual review checklist |

## Notes

- Seed C17693; its first labelled step is on day 2, hour 17.9. Edges are remote logons of people (HUMAN_OK, LogOn).
- The seed time comes from the labels here. In the dashboard it comes from an alert, which usually fires later, so these recall figures are optimistic.
- Trees per variant: ..\lanl\out\spread/tree_<n>.csv (row-level, do not commit). Summary: spread_summary.csv.
