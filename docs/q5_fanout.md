# Q5: does the source host of an alert connect to unusually many hosts over SMB/RPC?

Step 5 of TV3. This page explains the result; the numbers are in `reports/q5/group_summary.csv`, built by
`pipeline/run_q5.py` and counted again, independently, by `pipeline/check_q5.py`.

## What is measured

- **SMB/RPC fan-out** of a host on a day = the number of distinct hosts it opened a connection to on port 135 (RPC),
  139 or 445 (SMB) that day. A destination reached many times counts once. The column is `host_day.fanout_smb_rpc`
  of the curated layer.
- **Fan-out rank** = the share of hosts of the same day with a lower fan-out (`percent_rank`). Rank 0.95 means the host
  is in the 5% of hosts with the highest fan-out that day. There are two ranks: `rank_all` (against every host in
  `host_day`; the same definition as `src_fanout_rank_pct` in the TV4 alerts) and `rank_active` (only against hosts
  that started at least one flow that day).
- **Days 1-23 only.** Flows are complete on days 1-15 (`full`), about 1/6 on days 16-23 (`partial`) and almost absent from
  day 24. From day 24 the rank is empty, not 0.
- A host has a row on a day only if it appears in the logon log or in the flows of that day.

## Groups compared (days 1-23)

Numbers in brackets are host-days. Conclusions use `full` days (1-15) only; see Limits.

- **Every host** (137,100): about half of the host-days have fan-out > 0, median 0, p90 = 4. 3.8% have rank >= 0.95 and
  0.7% have rank >= 0.99.
- **C17693 on attack days** (8): all 8 have fan-out > 0, median 14, maximum 305. 5 of 8 (62.5%) have rank >= 0.95.
- **C17693 on days without an attack step** (4): median 0, maximum 2, no day has rank >= 0.95. Compared with itself, the
  host changes behaviour on attack days.
- **The other three red team hosts on attack days** (9): median 1, maximum 5, 1 of 9 has rank >= 0.95, none >= 0.99.
  On their days without an attack step (10): median 0, maximum 3, none >= 0.95. The difference is small.
- **Source hosts of the 20 top-scoring non-red-team alerts per day, days 4-23** (228): 11.0% have rank >= 0.95
  (baseline 3.8%) and 2.6% have rank >= 0.99 (baseline 0.7%): about 3 times the baseline, yet 89% stay below 0.95.

## With and without C17693

C17693 has 701 of the 749 red team steps, so "red team" is almost only C17693. The groups are therefore split in two. The
result differs: **the fan-out signal sits almost entirely in C17693.** Without it there is no clear signal. So the
claim "fan-out detects the red team" is too strong; "fan-out is high on the host that spread the most" is what the
data supports.

## Conclusion for Q5

1. High source-host fan-out is **supporting evidence**, not a condition to confirm an alert. It can rank the review order
   for alerts from a host that spreads widely, like C17693. It must not remove alerts of low-fan-out hosts: three of the
   four red team hosts have low fan-out.
2. For ordinary alerts, fan-out is above the baseline but does not separate them: it does not remove false alarms.
3. The sample is small: 8 host-days of one host. This is a description, not a test.

## Limits

- **Days 16-23 (`partial`) are less reliable.** The flows are about 1/6 of normal, so fan-out is undercounted, and since
  about 95% of hosts have fan-out 0, a fan-out of 1 already reaches rank 0.95. For example, C17693 on a day without an
  attack step in this group has rank 0.95 from fan-out = 1. Its two attack days in this group both have fan-out 0.
  Always read the rank together with `flow_coverage`.
- **Days 24-30 cannot be measured.** The red team is active until day 30 (C17693 on days 27-30) but flows are almost absent.
- Flows cover few logons (see V8): 6% of ordinary logons have a flow, the red team 1%. So this is the network behaviour of
  the source host, not a confirmation of each logon.
- There are only 22 red team host-days in days 1-23 (10 for C17693, 12 for the other three).

## For TV4 and V3

The TV4 column `src_fanout_rank_pct` equals `rank_all` for every alert of days 1-23 (151,983 alerts, 0 differences) and is
empty from day 24, as agreed. Suggestion for V3: show the rank next to `src_flow_coverage`, and grey it out on `partial` days.

## Run again

```
python pipeline/run_q5.py   --out <out> --memory-limit 14GB     # the group alert_top20 needs <out>/tv4/alerts_user_day.parquet
python pipeline/check_q5.py --out <out>
python -m unittest tests.test_q5
```
