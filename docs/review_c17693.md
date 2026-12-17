# Alert review: the 20 shared alerts and the unlabelled logons of C17693

Step 6 of TV3. Method: [review_checklist.md](review_checklist.md). Counts only are in `reports/review/`
(`label_summary.csv`, `agreement.csv`, `c17693_scope.csv`), built by `pipeline/run_review.py` and recounted by
`pipeline/check_review.py`. The files that name users and hosts stay in `<out>/tv3/` and are not committed.

## What was reviewed

- **The 20 shared alerts**: the first 20 rows of the TV4 top-50 table (false alarms of other source hosts; C17693 is not in it).
- **The C17693 case**: the red team labels miss part of the attack, so the logons of C17693 that nobody has judged are
  reviewed. In the clean layer (people, successes, remote `LogOn`) C17693 has 562 (user, destination) edges to 395 hosts.
  421 edges have a red team step of the same user, source and destination; **141 edges have none** (47 users, 105 hosts that
  have no labelled step at all). Each edge is reviewed through its first logon.
- The "534 hosts, 291 labelled" of the glossary and the 243 unlabelled hosts of the checklist count the raw logs, failures and
  machine accounts included. They do not apply to the clean layer: 534 becomes 395.

## How the labels were made

The eight questions are answered from numbers (`e_*` columns) with the thresholds of the checklist page, then the label rule is
applied. **This is a rule-based review, not a person reading each alert.** The counting code is separate from TV4's, but the
thresholds are the same ones, so the 20/20 below shows that two counts agree, not that two people agree. A person should still
read a sample (the evidence file has every number behind every answer).

## Results

- **Shared 20**: 18 labelled (a), 2 labelled (c), none (b). Agreement with TV4: **20/20, Cohen's Kappa 1.000**
  (`analysis/apply_exclusions.py`: pass at 16/20). The evidence numbers of Q2, Q3, Q4, Q6 and Q7 are equal to TV4's for all 20.
  Two definitions differ and did not change a label here: Q5 counts a new edge as a (user, source, destination) triple like
  the curated `edge` table, TV4 counts (user, destination) pairs; and Q8 looks at every logon of the user to the destination
  in the hour (as TV4), not only the first.
- **C17693, 141 edges**: **88 (c)**, 53 (a), none (b). In the clean layer there is no row that should have been filtered (Q1 is
  No everywhere).
- Reasons of the (a) labels: shared 20: 10 accounts without a baseline (no remote logon in the 7 previous days), 11 regular
  multi-host accounts, 2 shared servers, 1 without a reason. C17693: 40 regular multi-host accounts, 12 shared servers, 8 accounts
  without a baseline, 4 without a reason.

## What the C17693 case shows

1. **The labels are very likely incomplete.** Of the 141 edges: 125 (89%) belong to a user who has a labelled step from C17693,
   113 (80%) of them on the same day, 140 (99%) fall on a day when C17693 has labelled steps, and all 141 are NTLM only (the red
   team is 100% NTLM). They look like unlabelled steps of the same attack, so precision against the labels is a lower bound.
2. **The checklist separates (c) from (a) weakly here.** Q5 (new edges from the source host in an hour) is Yes for 128 of 141,
   because C17693 makes new edges all the time. So (c) mostly means Q5 plus one more Yes (Q6, Q7 or Q8): 86 of the 88 (c) items have
   Q5 Yes, and 42 of the 53 (a) items have Q5 as their only Yes (5 have no Yes at all). By the outside evidence (same user, same host, same day, NTLM) (a) and (c) look alike:
   46 of 53 (a) and 79 of 88 (c) belong to users with a labelled step from C17693. Treat the 53 (a) as unconfirmed, not as cleared.
3. **Q3 and Q4 describe the red team accounts too.** 118 of 141 items are by accounts that log on to many hosts on most days of
   31-58, as do 13 of the 20 shared alerts. The reason that explains an ordinary false alarm also fits the compromised accounts.

## Where the labels go (checklist, "feed the labels back")

- **(b) cleaning fixes (`pipeline/clean/`)**: none. No reviewed alert is built on a filtered row.
- **(a) exclusion rules (TV4 b6)**:
  - `cold_start_account` already exists in TV4's `apply_exclusions.py`. It covers 10 of the 18 shared (a). On TV4's own table it
    covers 35 of 45 (a) and 1 of 5 (c); in the TV4 run it touches 19 red team user-days and keeps 26 of 27 above the threshold at
    a budget of 20 (`apply_exclusions.py --apply-rules`, 17/12, branch `hung-dev` e14f2c8).
  - "Regular multi-host account" and "shared server" are **not** rules yet: both are computed over days 31-58 or 1-58, so they use
    the future and cannot run on day d. A causal version (only days before d) is needed, and given point 3 above its effect on red
    team recall must be measured before it is adopted.
  - The 53 (a) of C17693 give **no rule**: a rule built on them would lower the scores of the attack itself.
- **(c) into Q4 and the report**: 2 shared + 88 C17693 items. `<out>/tv3/review_c_items_for_q4.csv` (user, source, destination,
  day, time) is the input for the spread tree: 31 users and 79 destinations for C17693, on days 2, 3, 9, 13, 14 and 27.

## Limits

- Rule-based labels (see above) and the thresholds are TV4's, provisional like the checklist says. A threshold of 2 Yes in Q5-Q8
  is provisional; with "No data counts as No" the cold-start accounts (days 4-10) mostly end as (a).
- Q4, Q5 and Q8 are checked against TV4 (Q4 equal; Q5 and Q8 differ in definition as above) but not recounted separately in
  `check_review.py`; Q2, Q3, Q6 and Q7 are recounted with pandas.
- 141 edges are the reviewed unit, not alerts of a threshold: this is not "the alerts of C17693".

## Run again

```
python pipeline/run_review.py   --out <out> --memory-limit 14GB   # needs <out>/tv4/manual_review_top50.csv (TV4, branch hung-dev)
python pipeline/check_review.py --out <out>
python -m unittest tests.test_review
python analysis/apply_exclusions.py --out <out> --apply-rules --tv4-csv <out>/tv4/manual_review_top50_tv4.csv --tv3-csv <out>/tv3/review_shared20_tv3.csv   # TV4
```
