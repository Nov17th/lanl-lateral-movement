# TV6 iteration log (b1-b6)

Merged on 13/12 from the per-step files (oldest step first). Until 13/12 the code lived in a local `tv6/` folder
outside the repo; file paths below are rewritten to repo paths. Paths that still start with `tv6/` (`tv6/.deps`,
`tv6/.teamenv`, `tv6/local/preview_tv6.sh`, `tv6/local/render_v7_preview.py`, `tv6/local/`) are TV6's local tools, not in the repo.

---

## Iteration log: TV6 b1 row (to copy into the team's log; the team renumbers the rounds)

| Round | Question it serves | Check | Found | Action | Re-check |
|---|---|---|---|---|---|
| 11 (TV6 b1, 08/12) | Q4 (TV6's part): is proc clean enough to join with auth (b2), and can "a process new on the host" be measured | `pipeline/run_clean_proc.py` over all 58 days: nulls, "?", duplicate rows, name formats, times outside their day; row counts against `report_proc.md` and `proc_coverage_by_day.csv`; share of new (host, process) pairs by host age | No nulls, "?" or duplicate rows; 335,842,571 Start rows, matching day by day. 86.6% of Starts run under machine accounts. 34 machine accounts run on a host with another name (2% of machine-account Starts, mostly C3552$ on C15888). At host age 0 days 100% of pairs are new, at 1 day 19%, at 2 days 11%, and after the first week still 1-12% a day (22% at age 14 days, a rollout). 51.7% of new pairs on hosts older than 7 days come from rollouts (a process new on >= 100 hosts the same day; the largest on day 15) | Keep only Start; keep every account kind and add the column `acct_kind`; drop no other row; sort by (comp, time). Add the tables `host_proc` (processes per host) and `proc_rarity`. Note the warm-up and rollout caveats for b2 | 24/24 checks PASS (`reports/tv6/clean_proc/report.md`); a rerun with the same library versions gives byte-identical files (on the team's versions: the same rows, §12). b2 picks its warm-up window and its rollout handling from `warmup_by_host_age.csv` and `new_pairs_by_day.csv` |

---

## Iteration log: TV6 b2 row (to copy into the team's log; the team renumbers the rounds)

| Round | Question it serves | Check | Found | Action | Re-check |
|---|---|---|---|---|---|
| 12 (TV6 b2, 10/12) | Q4 (TV6's part): what runs on a host after a logon; does the "new process" signal hold over all logons, and does it show on hosts outside the labels | `pipeline/run_logon_proc.py`: joins 100.9 million remote logons with the process starts in the 10 min after each; compared with TV1's round 10; tried a per-host warm-up and 24-hour spread cut-offs; checked the 534 hosts C17693 reached | Reproduces TV1's numbers exactly (724 events; 82.3 / 9.8 / 36.0%); over all ordinary logons: 47.1 / 0.2 / 0.7%. A per-host warm-up barely changes the result (34.3% vs 0.645%). Rollout filter (spread < 100 hosts in 24 h): red team 31.8%, ordinary 0.389% (82 times as often). On its own it still flags ~5,000 logons a day. 61 of 220 hosts outside the labels show the signal (15.1% of C17693's logons to them, against 0.65% normally), only on days 9 and 13-16; 56 of the 61 share a new process with labelled hosts. P8920, P14583, P14582, P8881 are new almost only on hosts C17693 reached (P14583: 73 of 73 hosts) | Join by time, not cut at midnight (0.49% of logons cross it); counts = NULL when the destination has no proc that day; keep the 4 spread cut-offs to compare, none chosen; use "new process" as a feature or as context, not as an alert of its own; sent TV1 the 61 hosts and the processes that look like attacker tools for a manual check (question 8 of the checklist) | 12 PASS, 0 FAIL (`reports/tv6/logon_proc/report.md`); counts by running sums match a direct join on a sample of 18,268 logons. First run on a stopgap (HUMAN_OK filter on raw auth); rerun on TV3's clean layer (commit 0abb087): the same 100,879,723 logons, every output file byte-identical. No cut-off was chosen later either: b3 turns all four into one rarity feature (b3/b6 §1) |

---

## Iteration log: TV6 b3 (Isolation Forest) and b6 (ML line on V7), 11/12

## 0. Inputs from teammates

TV4's code (`analysis/feature_spec.py`, `run_features.py`, `score_anomalies.py`, `alerting.py`, `evaluate_q6.py`) is
on main since 18/12, and TV6's scripts import it from the repo. Before that, TV6 ran a separate copy of TV4's branch
`hung-dev` (`2cd9c7e` from 11/12, `57d5308` from 13/12, §5); the switch is in §13. TV4's steps were run locally on
18/12 in the team environment (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6, pyarrow 26.0.1, scikit-learn 1.9.1):

- `analysis/run_features.py --source-mode clean`: 100,879,723 logons, an exact match with TV3's
  `curated/edge_day`. `features_user_hour` has 6,384,239 rows; red team user-hours aligned 282/282.
- `analysis/score_anomalies.py`, then `analysis/evaluate_q6.py` (pre-review). At 20/day, Full catches
  14.9% of red team user-days and 45.7% of events; No-NTLM catches 11.4% and 37.3%.

## 1. Decided before any result was seen

| Choice | Value | Why |
|---|---|---|
| Model | scikit-learn `IsolationForest`, defaults (100 trees, 256 rows per tree, all features, no bootstrap) | Plan: unsupervised second opinion. Defaults, so nothing is tuned on the labels |
| Training | refit per day on days d-7..d-1, score day d; days 1-3 not scored | Same causal window as TV4. The plan rules out using later days |
| Feature sets | TV4 registry `no_ntlm` and `full`, each with and without proc | Plan: "with and without the new-process features". D7 requires reporting without NTLM |
| Proc features | `proc_n_dst_new`, `proc_share_new`, `proc_max_rarity` | b2's "new on host after warm-up" plus rarity over all four b2 spread cut-offs, so no cut-off is picked from the labels |
| Missing proc | fill 0 | Missing data must never raise a score |
| Transform | log1p on counts | Heavy tails. TV4 does the same before its z-scores |
| Unit | user-day = max over hours | V7's unit (TV4) |
| Seeds | 0 (main), 1, 2 | Report the spread, not one lucky seed |
| Join | `(user_id, hour_bin)` with b2 logons, not TV4's suggested `(top_dst_comp, day, hour)` | Counts only processes after this account's own logons |
| Yardstick | TV4's evaluation code (`evaluate_q6.py`; `alerting.py` since 18/12), unchanged | Lines comparable with TV4's on V7 |

## 2. First results and what was added after seeing them

The first b6 run (4 models) put the Isolation Forest far above the z-score, and that still holds on TV4's code on
main (numbers from the 18/12 run): at 20/day, IF without NTLM catches 54.9% of red team user-days and 73.2% of events;
the z-score No-NTLM catches 11.4% and 37.3%. A gap this large needed explaining before it is reported, so two checks
were added. Both are labelled as added after the first results:

1. **Source-host control** (b3 models `if_no_ntlm_no_srchost[_proc]`). TV4's `max_src_distinct_users` counted the
   users on the source host over the whole day, so it saw later hours (TV4 changed it on 17/12 to count only up to the
   hour). It can also single out C17693, which holds 701/749 events. Without the source-host group, the IF still
   catches 54.9% of user-days and 73.5% of events at 20/day; with proc, 56.0% and 76.5%. The gap to the z-score is
   not that feature.
2. **How the budget is spent over the days** (b6 diagnostic). Most alerts of every list fall on day 6: at 20/day,
   621 of the z-score No-NTLM's 983 alerts on days 4-30, and 675 of IF + proc's 1,453. The first version of this check
   also ranked user-days within each day (a fixed number of alerts a day); that ranking needs the whole day's scores,
   the look-ahead TV4 removed, so it was dropped on 18/12, and the per-day threshold X_d now plays its role (§13).

Nothing in §1 was changed after the results. The IF's threshold floor, set when TV4's per-day threshold arrived, is
in §13.

## 3. Results (main seed; the range over 3 seeds is in brackets, from `reports/tv6/evaluate_ml/report.md`)

Run of 18/12 on TV4's code on main; latency of the lists with the new-process features from the run of 19/12 (§14).
The rule is TV4's: a budget B (alerts/day) gives each day d a threshold X_d from days d-7..d-1 only; a red team
user-day is caught when an hour at or after its first red team hour crosses X_d; latency = alert time - first red team
second, where the alert time is the end of that hour, or 10 min later for the lists with the new-process features
(§14). The IF's X_d has no floor (§13).

| At 20 alerts/day | Alerts/day, days 4-30 | User-days | Events | Alerts/day, quiet days 31-58 | Median latency |
|---|---|---|---|---|---|
| Z-score No-NTLM, pre-review | 36.4 | 11.4% | 37.3% | 19.4 | 47 min |
| Z-score No-NTLM, post-review (V7 main) | 46.3 | 24.6% | 57.6% | 19.6 | 47 min |
| IF, no NTLM | 58.5 | 54.9% (54.9-57.7) | 73.2% (73.2-75.8) | 18.9 | 31 min |
| IF + new processes, no NTLM | 53.8 | 60.0% (53.7-60.0) | 79.7% (74.7-79.7) | 19.6 | 43 min |

- **Alerts per day:** on the quiet days every list raises about the budget (18-20/day). On days 4-30 every list raises
  more than the budget, because those days run hotter than the days before them (day 6 above all: 21-63% of each
  list's alerts on days 4-30); most IF lists more so. V7's x-axis is the alerts per day on days 4-30, so its lines
  compare at equal volume. At equal or lower volume the IF still catches more: IF (full) at budget 20 raises 34.5/day
  and catches 58.9% of user-days and 75.6% of events; the z-score (full, post-review) at budget 20 raises 41.3/day and
  catches 27.4% and 60.4%.
- **New-process features:** at 20/day, +6.5 points of events and +5.1 of user-days (no NTLM), at +0.7 alerts/day on
  quiet days, but the seed ranges overlap, and the gain changes sign across budgets and pairs (no NTLM at 50/day: +1.3
  events, -1.2 user-days; with NTLM at 20/day: +2.1 events, -1.8 user-days; source-host control at 20/day: +3.0
  events, +1.1 user-days). The gain is not clear, and it costs 10 min of latency on every alert (§14).
- **What the IF adds next to the z-score:** at 20/day, IF + proc catches 86 red team user-days that the pre-review
  z-score misses and misses 1 of its 20; against the post-review line, 63 and 1 of 43. It costs 38.4 extra alerts/day
  on days 4-30 (28.6 against post-review), of which 0.37/day are unlabelled alerts from C17693, so most extra alerts
  are not the known attacker. Both lists together: 74.9 alerts/day, 60.6% of user-days, 79.8% of events.
- **A different view:** the Spearman correlation between the z-score (No-NTLM) and IF + proc on eval user-days is 0.50.
- **Latency:** the IF's median is 30-32 min without the new-process features and 41-43 min with them (their alert
  waits 10 min for the process window, §14); the z-score's 47 min.

## 4. Change ledger

- New: `analysis/sql/if_01_user_hour_proc_features.sql`, `analysis/isolation_forest.py`, `analysis/evaluate_ml.py`,
  `dashboard/ml_overlay.py`, `tv6/local/render_v7_preview.py`, and tests `tests/test_ml_overlay.py` plus
  two new tests in `test_process_data.py`.
- b5: `ProcessStore.user_destinations`, `resolve_context` and `process_tab.render_from_context` handle
  the V3 -> V4 hand-off. A user alert opens the host the account reached that hour with the most logons
  followed by a new process.
- Not changed: b1/b2 outputs, TV4's code and outputs, red team data, TV4's evaluation definitions.
- Verified by running: b3 (10/10 PASS, 990 fits, 289 s), b6 (5/5 PASS; it reproduces TV4's own curves
  with max abs diff 0), dashboard tests 25 pass, V7 rendered and looked at
  (screenshots kept outside the repo since 18/12: the reports hold counts only).

## 5. Update 13/12: TV4 pushed `00b2cbc` and `57d5308` (b5 review, R1 comparison)

- TV4's pipeline code (`run_features`, `score_anomalies`, `evaluate_q6`, `feature_spec`) is unchanged; the new
  commits add the b5 review (`review_evidence.py`, cold-start rule applied by `apply_exclusions.py`) and make V3/V7
  read post-review scores. TV4's code is now kept as `tv6/.deps/tv4_57d5308`; the team env was rebuilt as
  `tv6/.teamenv` (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6, pyarrow 26.0.1, + scikit-learn 1.9.1 that
  `apply_exclusions.py` imports). Logs: `tv6/local/tv4_runs/57d5308/`.
- **Rerunning TV4's features is not bit-exact.** Two runs with the same code and input differ in
  `sum_new_dst_rarity` on 1,305 of 6,384,239 user-hours, in the last floating-point digit (parallel SUM order).
  Scores move by up to 0.047 and 5 thresholds move; caught user-days and events are equal at every budget and
  `eval_q6_summary.json` is byte-identical. Reported to TV4.
- **b3 rerun on the regenerated features** (`--tv4-src tv6/.deps/tv4_57d5308`): all three outputs have identical
  content to the 11/12 run (0 rows differ in 6,096,663 user-hours); 10/10 PASS. The noise does not reach the IF.
- TV4's b5 chain was reproduced (export -> `review_evidence.py` -> `apply_exclusions.py --apply-rules` ->
  `evaluate_q6.py --suffix _post_review`). On TV4's code on main (18/12): 45 (a) / 5 (c) labels; the cold-start rule
  down-weights 13,541 user-days (3,563 on days 4-30, 19 of them red team). `review_evidence.py` only finds `clean/` and `curated/` next
  to `--out`, not inside it (the team layout), so it was run through a scratch folder of symlinks; reported to TV4.
- **b6 additions** (TV4's yardstick unchanged; `eval_if_curves.parquet` byte-identical):
  1. TV4's post-review curves, now V7's main line, next to the IF (check K4b: recomputed = TV4's file).
  2. Same-budget comparison with the floor rules (the plan's "the floor to beat"), `reports/tv6/evaluate_ml/floor.csv`.
  3. Diagnostic: share of each list's 20/day alerts that are cold-start accounts, `reports/tv6/evaluate_ml/cold_start.csv`.
- What these additions show (numbers from the 18/12 run; the post-review comparison is in §3): with R1's own 159
  alerts/day as the budget, the z-score Full (post-review) catches 55.4% of user-days (R1: 66.3%), IF full 77.1% and
  IF full + proc 84.0%, at 150, 160 and 168 alerts/day on the quiet days against R1's 65. At 20/day, 83-86% of the
  pre-review z-score's alerts on days 4-30 are cold-start accounts (the day-6 flood), 28-34% after TV4's review; the
  IF lists 29-52%, and they hold 13-17 red team user-days among them, the z-score lists 0-1.

---

## Iteration log: TV6 b4 (machine groups, V6), 13/12

## 0. Inputs from teammates

- TV3's curated layer (`edge_day`, `dim_host` with `role`, commit `0abb087`), run locally on 10/12.
- TV1's spread tree: `spread()` in `checks/lanl_spread_check.py` (main). V6 imports it instead of copying it, so
  V5 and V6 build the same tree. On b2's `logon_proc` it reproduces TV1's report exactly (2 hops, 24 h, 9 h
  look-back from C17693: 395 + 122 = 517 hosts). Replaced on 16/12 by the team's tree `analysis/spread.py` (§8).
- TV5's shell (`minhvh-dev`): `style_figure`, `InvestigationContext`; V6 slot "V6 · Host clusters (optional)".

## 1. Decided before any red team number was looked at

| Choice | Value | Why |
|---|---|---|
| What a group is | Hosts that the same accounts work on (source or destination of their logons) | No host names, subnets or asset list in LANL. "Isolate the group" only makes sense if a group is how people use machines |
| Left out of grouping | TV3's servers (156); accounts on > 55 hosts (99th percentile, from the data) | Everyone uses the servers, and admin-like accounts touch everything, so either would glue all groups into one. Servers get their own column in V6 |
| Pair weight | each account on k hosts adds 1/(k-1) per pair; `ROUND(.., 9)` | A personal account links its few hosts strongly; a busy one adds little. Rounding keeps the parallel SUM order-independent (TV4's features show the problem; noted to TV4) |
| Algorithm | Louvain, NetworkX 3.6.1, seed 0 | Standard community method for weighted graphs (lecture 10); fast (1-2 s) |
| Resolution rule | smallest of {1, 2, 3, 5, 8} with largest group <= 500 hosts and pairwise seed ARI >= 0.7 | A group must be small enough to isolate as one action, and must not depend on the seed. Labels play no part |
| Minimum group | 5 hosts | Smaller ones are "ungrouped" in V6 |
| Period | main map days 1-58 (as TV3's role); robustness map days 31-58 | Days 31-58 have no labelled red team, so the attacker's own logons cannot shape that map |
| Evaluation | in time order, is each new grouped red team target in a group already touched? Baseline = share of grouped hosts inside the touched groups | Answers the V6 decision ("isolate the whole group?") against isolating the same number of hosts at random |

Scan (label-free): resolutions 1 and 2 give a largest group of 2,029 and 1,179 hosts; **3** is the first that
passes (largest 472, median 76.5, 114 groups, min seed ARI 0.78).

## 2. First results and what was added after seeing them

- Labelled targets: 215/301 in groups, 51 on shared servers, 35 ungrouped (main map).
- Same day: the next new target was in an already-touched group 69% of the time (days 31-58 map: 63%) vs 19% (18%)
  at random: lift 3.7 (3.4). Over all earlier days: 80% vs 41% (77% vs 38%): lift 1.9-2.0.
- But the median cost was about 1,500 hosts inside the touched groups. **Added after these results**, as a
  labelled diagnostic: the same-day walk split by how many groups were touched at that moment. Conservative map:
  2-3 groups touched -> 37% vs 3% at random (~262 hosts); 4-10 -> 67% vs 10% (~972); > 10 -> 71% vs 31% (~2,757).
  So whole-group isolation is selective early in an incident and stops paying off after about 10 groups.
  V6 quotes this table and marks the row that applies to the spread on screen.
- Robustness: the two maps agree only moderately (ARI 0.38), so the map is a snapshot. Results are given under
  both; the days 31-58 one is the headline.

Nothing in §1 was changed after the results.

## 3. V6 view

- Rows: accounts the spread moved through (TV1's `via_user`), in order of first contact. Columns: groups in order
  of first contact, then shared servers and ungrouped hosts (dotted divider). Cell: hosts reached, binned 1 /
  2-3 / 4-9 / 10+ on an ordinal blue ramp (dataviz reference steps 250-700). Hover: hosts, new processes, first
  contact.
- "Groups to isolate" table: hosts in group, reached, share reached, reached hosts with a new process within
  10 min (b2's `n_new_mature_10m`), cumulative hosts if isolated in this order.
- Default horizon 24 h after the seed, the setting the evidence above covers. From a V3 alert: a host alert
  seeds at that host; a user alert seeds at the host the account logged on from most in that hour (TV4's
  `primary_src_comp` rule). Replaced on 16/12 by the dashboard clock and an account start (§8).
- Fixed after the first look at the page: on days 1-3 every host is in b2's proc warm-up, where
  `n_new_mature_10m` is 0, not NULL. V6 first showed "0 hosts with a new process"; it now treats warm-up hosts as
  unknown and shows "0 of 0 known".

## 4. Change ledger

- New: `analysis/sql/groups_01_user_host.sql`, `analysis/sql/groups_02_host_pairs.sql`, `analysis/machine_groups.py`, `dashboard/group_data.py`,
  `dashboard/views/host_groups.py`, `tests/test_group_data.py`, `tests/test_host_groups.py`,
  `tv6/local/preview_tv6.sh` (the alias `preview_b5.sh` was removed on 13/12).
- Environment: `networkx==3.6.1` added to the local environment (in the team's `requirements.txt` since 18/12).
- Not changed: b1-b3 outputs, TV1's and TV3's code and outputs, TV4's code, red team data.
- Verified by running: b4 8/8 PASS (20 s); 35 dashboard tests pass in the assembled tree; V6 rendered and looked
  at (24 h and whole campaign); Streamlit AppTest of V6 standalone and from a V3 user context: no exception.

---

## 6. Move into the repo (13/12, branch `datdq-dev/tv6-work`)

TV6's work moved from the local `tv6/` folder into the repo layout (`pipeline/`, `analysis/`, `dashboard/`, `tests/`,
`docs/`, `reports/tv6/`); run guide `docs/tv6.md`. Code renamed by what it does, not by plan step:

| Step | Before | Now |
|---|---|---|
| b1 | `tv6/run_b1.py`, `tv6/sql/b1_*` | `pipeline/run_clean_proc.py`, `pipeline/clean/proc_01_start_only.sql`, `pipeline/curated/proc_0[12]_*.sql` |
| b2 | `tv6/run_b2.py`, `tv6/sql/b2_*` | `pipeline/run_logon_proc.py`, `pipeline/curated/logon_proc_0[0-7]_*.sql` |
| b3 | `tv6/run_b3.py`, `tv6/sql/b3_01_*` | `analysis/isolation_forest.py`, `analysis/sql/if_01_user_hour_proc_features.sql` |
| b4 | `tv6/run_b4.py`, `tv6/sql/b4_*` | `analysis/machine_groups.py`, `analysis/sql/groups_0[12]_*.sql` |
| b6 | `tv6/run_b6.py` | `analysis/evaluate_ml.py` |
| hand-off | `tv6/handoff/*.py`, `tv6/handoff/out/` | `pipeline/make_proc_handoff.py`, `pipeline/validate_clean_proc.py`, `reports/tv6/handoff/` |
| reports | `tv6/reports/bN_<name>` | `reports/tv6/<step>/<name>` |

- Code changes are paths only: SQL and report folders, report file names without the `bN_` prefix, `--reports`
  defaults, `--repo` (b2) and `--tv4-src` (b3, b6) defaulting to the repo root; b3/b6 stop with a clear message
  while TV4's `analysis/` is not in the checkout yet. No query, parameter, threshold or check changed.
- Data paths unchanged (`<LANL_DATA>/clean/proc`, `<LANL_DATA>/curated/tv6/...`), so the dashboard and the notes
  sent to teammates still hold.
- Verified by running every step from the repo on the real data: all 128 TV6 data files are byte-identical to the
  snapshot taken before the move (b1 60, b2 61, b3 3, b4 3, b6 1); every check list has the same ids and statuses;
  regenerated reports differ only in paths, timestamps and fit times. 35 dashboard tests pass; V6 runs in Streamlit
  (AppTest) standalone and from a V3 context.
- Also fixed while moving: the catalog rows proposed to TV2 (in the hand-off note for TV2) had unquoted commas in the
  grain column ("One (host, process)"), which broke them as CSV; they are now valid 13-column rows.

## 7. Code cleanup (14/12)

- Docstrings, comments, check names, report text and dashboard text no longer name team members or plan steps;
  each file says only what it does. The rule-based anomaly score (`analysis/score_anomalies.py`) is called "the
  z-score" in this code and its reports.
- Renamed: `--tv4-src` -> `--src` (`isolation_forest.py`, `evaluate_ml.py`); `compare.csv` columns `tv4_*` ->
  `zscore_*` and `rt_ud_only_tv4` -> `rt_ud_only_zscore`; SQL parameter tables `b2_params` -> `logon_params`,
  `b4_params` -> `group_params`; manifests carry `"script"` instead of `"step"`.
- Kept: data paths (`curated/tv6/b3`, `b4`, `b6`, `b4_summary.json`), the run tag `tv6_if` inside
  `eval_if_curves.parquet`, and the ownership fields of the hand-off manifest (`prepared_by`, `storage_owner`).
- No query, parameter, threshold or check changed. Verified by rerunning every step: 127 of 128 data files are
  byte-identical; `b4_summary.json` differs only in the renamed key (with the old key put back it has the old
  sha256). Check ids, statuses and values are unchanged (two value strings reworded); report CSVs are unchanged
  apart from fit times, the renamed headers and one label. 35 tests pass.
- Reports rendered from data: each script has a `write_report()` and a small `md_table()`; table layouts are
  column maps at the top of the file. The method text that every report repeated (why Isolation Forest, the
  training and resolution rules, metric definitions) is no longer printed by code: it is in sections 1 of this
  log. `pipeline/run_clean_proc.py` now writes paths relative to the data root (its manifest and report held
  absolute local paths) and records `params` (threads, memory) instead of every argument. Rerun of every step:
  all 128 data files identical to the run above; check ids, statuses and values unchanged.

## 8. V6 after the dashboard review of 15/12 (16/12)

The team's review (`README_1512.md`, issues 1-3) named four things in V6. Fixed as follows; nothing else changed.

| Review point | Before | Now | Why |
|---|---|---|---|
| Issue 1: investigation views see only up to "now" | horizon 24 h / 3 days / 7 days / until day 58 after the seed | the dashboard clock (`dashboard/clock.py`): no spread before the alert is raised (end of its scored hour); then "Live" (up to the clock) or "When the alert was raised", as in V5 | an analyst on shift has only what happened so far |
| Issue 1: groups built from all 58 days | not stated | stated in V6 (caption), `analysis/machine_groups.py` (comment at `MAIN_DAYS`) and `dashboard/group_data.py`: the map is a fixed host inventory, like a SOC's asset list; only the spread follows the clock. The days 31-58 map (§1) checks it does not hinge on the attacker | the review accepts it if written down |
| Issue 2: look-back from the labels | 9 h (C17693 moved 8 h 45 before its first label) | 24 h, `analysis.spread.LOOK_BACK_H` = the spread window: if the alerted host was itself reached in a spread, it was reached at most one window before the flagged step | parameters from reasoning, labels only to measure |
| Issue 3: one spread tree | TV1's prototype `spread()` ("2 hops, 24 h": every logon at hop 2), seed = the account's busiest source host in that hour for a user alert | the team's tree, `analysis/spread.py` via `dashboard/spread_data.py` (V5's): hop 1 every remote logon from the host or by the account; hop 2+ only new edges within 24 h; each host at its earliest time; all hops. A user alert starts from the account itself | same hosts and times as V5 |

- V6 now also reads `$LANL_OUT/analysis/spread/remote_logon.parquet` (`python analysis/spread.py --out $LANL_OUT`,
  ~10 s; built locally on 16/12 with main's script: 100,879,723 remote logons, the same count as `logon_proc`,
  138,909 new edges). The process columns still come from `logon_proc` (joined on the logon that reached the host).
- `analysis/spread.py`, `dashboard/spread_data.py` and `dashboard/clock.py` were on main, not on this branch, so the V6
  tests skipped themselves; main was merged into the branch on 18/12 and they now run.
- Check on the review's example (alert on C17693, day 2 hour 17): 3 hosts when the alert is raised (18:00), 19 by the
  end of day 2 through 3 relay hosts, as the review states; 34 by the end of day 3. An alert on account U620@DOM1
  starts from the account (2 hosts by the end of day 2).
- The red team evidence V6 quotes (§2) is unchanged: it is computed from the labels in `machine_groups.py`, not from
  V6's tree.

Change ledger
- `dashboard/group_data.py`: tree from `analysis/spread.py` instead of `checks/lanl_spread_check.py`; `LOOKBACK_S`
  (9 h), `DEPTH` (2), own `WINDOW_H` and `seed_for_user` removed; cut at `now`; needs `LANL_OUT` too.
- `dashboard/views/host_groups.py`: clock instead of the horizon choice; account or host start; text updated.
- `analysis/machine_groups.py`: comment only (the manifest hashes SQL and outputs, not the script; b4 not rerun).
- `tests/test_group_data.py` rewritten on a synthetic `remote_logon` (includes a check that V6's hosts, hops and
  times equal `analysis.spread.spread_tree`'s); `tests/test_host_groups.py` skip guard.
- Not changed: every data output of b1-b6, the machine groups, the process tab, the ML evaluation.
- Verified by running, in a scratch copy of main plus these files: 93 tests pass (29 of them TV6's); V6 rendered with
  Streamlit AppTest before the alert, live, at the alert, and from a V3 account alert: no exception.

## 9. The process tab and the rest of V6 under the review's rules (16/12)

§8 fixed what the review named. The same four rules were then applied to the rest of TV6's investigation views: the
V4 process tab (not named in the review, but V4 is one of the views that must stop at "now") and the parts of V6 that
§8 left as they were.

| Rule | Where | Before | Now | Why |
|---|---|---|---|---|
| 1: only up to "now" | process tab from a V3 alert | the alert's whole day, hours after the alert included | nothing before the alert is raised; then from 24 h before the alert (`analysis.spread.LOOK_BACK_H`, where V5's and V6's spread starts) to the clock, "Live" or "When the alert was raised", as in V5 and V6 | an analyst on shift has only what happened so far; the three views cover the same time |
| 1 | process tab inside V4 | V4's days, all of them | V4's days cut at the clock; a day that has not started shows a message | same |
| 1 | process tab, "hosts that ever ran it" | `proc_rarity.n_hosts`, counted over all 58 days | hosts that ran it up to the clock, from `proc_new_flags` (one row per host's first start; at the end of day 58 it equals `n_hosts` for all 62,938 processes) | for C1215 (alert day 9 12:00) every one of its 5 new processes showed more hosts than were known at the alert |
| 1 | process tab: logons followed by a new process, and the host order for a user alert | `n_new_mature_10m` read as soon as the logon is known, so up to 10 min ahead of the clock | a logon counts once its 10-min window has ended by the clock (for the host order: by the end of the alert's hour, when the alert is raised) | a count is known once its window is over, as the review says of the hourly score |
| 1 | V6, a reached host's "new process" flag | the same 10-min look-ahead | unknown until that window has ended by the clock | same |
| 1, 2 | V6, red team evidence | an info box under the matrix | its own expander, marked as an evaluation with the labels of the whole period | labels only measure; they are not something the analyst has at the clock |
| 2: parameters from reasoning | process tab | sources written only in the reports | `dashboard/process_data.py` names the source of each: 10 min = question 8 of the team's alert review checklist; 3-day warm-up = the label-free warm-up curve (b1: 100% / 19% / 11% / 6% of pairs new on a host's days 1-4); 100 hosts = the rollout cut-off set when cleaning proc, which reads no labels (b1 K30) | the labels compared 10/50/100/500 only later (b2) and did not move it; the tab still calls it a display default |
| 3: one definition | V6 and the process tab | each had its own `WARMUP_DAYS` | V6 imports `WINDOW_S` and `WARMUP_DAYS` from `dashboard/process_data.py` | one definition in one place |
| 3, 4 | process tab | | no change: its logons are remote logons only (`src_comp <> dst_comp`), the population the review's "new edge" uses; it uses neither new edges nor the tree; it reports no evaluation | |

- Not in scope here: rule 4 for the V7 ML line. `analysis/evaluate_ml.py` uses TV4's `evaluate_q6` helpers, so it
  has the latency and catch rules the review names for TV4; it was ported and rerun on TV4's new rules on 18/12 (§13).
- Example after the change (alert on host C1215, day 9 12:00, shown at 13:00): from day 8 12:00 to day 9 13:00, 391
  process starts, 5 processes new to the host (1 not widespread), no logon followed by a new process.

Change ledger
- `dashboard/process_data.py`: periods in seconds (`t_lo`, `t_hi` <= `now`) instead of whole days;
  `hosts_by_now` from `proc_new_flags` replaces `hosts_ever` from `proc_rarity` (no longer read by the tab); logons
  count once their window has ended; `HostActivity` gains `t_lo`, `t_hi`, `now`, `n_logons_done`; parameter sources.
- `dashboard/views/process_tab.py`: clock (`dashboard.clock.ensure()`), alert timing (`dashboard.spread_data.raised_at`,
  `start_of`), Live / When raised; `render_process_tab` keeps its arguments and adds `now=`; texts.
- `dashboard/group_data.py`, `dashboard/views/host_groups.py`: shared `WINDOW_S` / `WARMUP_DAYS`; flag waits for its
  window; evidence moved to an expander.
- Tests: the process tab view's tests skip until main's modules are there, like V6's; new tests that nothing after the
  clock shows (period, host counts, logon windows, axis, V6 flag).
- Docs: the integration note for TV5, `docs/tv6.md`, `docs/tv6-data-dictionary.md`.
- Not changed: every data output of b1-b6, the machine groups, the ML evaluation.
- Verified: on main plus TV6's files, 97 tests pass (33 of them TV6's); on TV5's branch plus TV6's files (the preview),
  42 pass; on this branch alone, 15 pass and 3 files skip. On the full data, no process start, logon or host count after
  the clock for three alerts. Both views rendered with Streamlit AppTest before the alert, when raised, for a user
  alert, and inside V4 with days before and after the clock: no exception.

## 10. V6 and the process tab against the visualization lectures (16/12)

The leader asked everyone to review their AI-written charts against the lecture slides (6, 7, 8, 10, 11, 14, 17):
whether the analyst can answer the plan's question at once, and whether an audience sees the point of each plot on a
slide. Review, principle by principle, with advice for the slides: `docs/tv6-viz-review.md` (the before/after
screenshots are kept with the slides, outside the repo).

| Lecture point | View | Before | Now |
|---|---|---|---|
| Title states the message (17, 11) | both | the chart's topic or a question | the finding as known at the clock, and a subtitle that says what to do |
| Visual hierarchy, eliminate clutter (17) | both | controls, long captions and number tiles before the chart | question, controls on one row, finding, chart; details in expanders (V6) or tabs (process tab, which V4 shows inside an expander) |
| Effective encoding (7, 14) | V6 | cells stretched to ~170×19 px bars, rotated labels, clipped axis title, continuous colourbar for 4 bins | fixed matrix cells with the count in each, horizontal labels with group sizes, the bins written out |
| Colour by job (7, 11, 17) | V6 | one blue ramp for groups and for servers and ungrouped hosts | blue for groups, gray for context (validated ordinal ramps), amber dot for a new process (the same amber as in the process tab) |
| Signal detection, balance data and context (8, 11) | process tab | a 6-minute burst squeezed into one column of a 26 h axis | zoomed to the new processes by default, whole period one click away |
| Direct labelling, enclosure (11, 8) | process tab | legend over the toolbar, alert line with a colliding label | keys in the subtitle; flagged hour as a band, or a note when it would fill the chart |
| Table rules (11) | V6 | "None" in cells, all-zero columns | "–", right-aligned numbers, "k of n" for new processes, share reached as a 0–100% bar |

- Not changed: data, tree, groups, parameters, what is known at the clock (§8-§9); TV5's and the leader's files.
- New: `dashboard/page_text.py` (title and subtitle in V5's look, keys in sentences); `tv6/local/preview_tv6.sh`
  copies it too.

Change ledger
- `dashboard/views/host_groups.py`: `finding()`, `matrix_cells()`, `legend_html()`, `groups_table()`; new
  `build_figure()` (numeric axes, two heatmaps, number and mark overlays); page order; `MAX_GROUPS` 20 → 11 for the
  matrix only (the table keeps every group).
- `dashboard/views/process_tab.py`: `finding()`, `focus_range()`; `build_figure()` without legend, with band or
  note and day-aware ticks; tiles removed; tabs for table and definitions.
- Tests: `tests/test_host_groups.py` rewritten for the new matrix and text; `tests/test_process_tab.py` gains title,
  zoom and band tests.
- Verified: on main plus TV6's files 102 tests pass (38 TV6); preview on TV5's branch 47; branch alone 15 pass and
  3 files skip. Rendered in headless Chrome (screenshots above) and with Streamlit AppTest in 10 states, the process
  tab inside an expander as V4 shows it: no exception.

## 11. The process tab and V6 on TV5's integration rules (18/12)

On 17/12 the leader merged TV5's PR #4 into main. That PR moved the clock into the page header
(`clock.header()`, `ensure()` unchanged) and added `docs/migrations.md`, which asks TV6 to agree the V4 process-tab
interface and V6's selection, time cutoff and spread contract. The user agreed to TV5's rules; both views now follow
them. The rule-by-rule table and the two lines that wire the views into the app went to TV5 and the leader as a note
(the leader adds the two lines when merging).

| TV5's rule | Before | Now |
|---|---|---|
| One data folder, the one V4 reads (`LANL_OUT`, or `data/`) | TV6's views needed a second variable, `LANL_DATA` | `process_data.tv6_root()`: `LANL_OUT` (or `data/`); `LANL_DATA` only overrides it for a separate copy |
| V4 passes its entity (user or host) and days | V4 had to find a user's hosts itself (`host_options` from its own 5,000-row table) | `render_for_entity(entity_type, entity_id, start_day, end_day)`: one call; a user's hosts come from `logon_proc` over V4's days, cut at the clock |
| Another selection starts afresh | the host picker kept the last host when it was among the new options | the picker's key belongs to the account or alert |
| V6 selection as V5 | its own labels and layout | V5's toggle "Start from the alert selected in the alert queue", V5's row of custom inputs and `LAST_DAY`, the flagged hour in V5's words |
| Tests in the team's runner (`python -m unittest discover -s tests`) | pytest only, and pytest is not in `requirements.txt`: the 5 TV6 files would fail to import there, or be skipped without a word | `unittest.TestCase` (pytest still runs them) |

- Not changed: what either view shows, its parameters, or its rules on the clock (§8–§10). TV5's and the leader's files
  are not changed; their two lines are in that note.
- Data paths unchanged. Locally `LANL_DATA` still points to the TV6 copy; in the team's folder no variable is needed.

Change ledger
- `dashboard/process_data.py`: `tv6_root()` replaces `data_root_from_env()`. `user_destinations(user, t_lo, t_hi,
  now=None)` takes any period, not one hour; `resolve_context` passes the alert's hour, so V3 hand-offs are unchanged.
- `dashboard/views/process_tab.py`: `render_for_entity()`; `render_process_tab(..., account=)`; the host picker's key is
  scoped to the account or alert; the "data not available" message gives the folder and the build commands; `render()`
  previews V4's choices (Host / User).
- `dashboard/group_data.py`, `dashboard/views/host_groups.py`: `tv6_root()` and V5's `spread_data.data_root()`
  replace the two env helpers; missing inputs are listed with their paths; V5's labels and layout for the alert choice.
- `dashboard/ml_overlay.py`: same folder rule (`tv6_root()`), so the V7 line needs no variable either.
- Usage lines in the 6 TV6 scripts, `docs/tv6.md`, `docs/tv6-data-dictionary.md`: `--data "${LANL_DATA:-$LANL_OUT}"`.
- Tests: the 5 TV6 files rewritten as `unittest`. New: `user_destinations` over V4's days and its clock check; the
  folder rule; the tab run as V4 runs it (AppTest: host, user, another account, unknown kind); V6 opened from an
  `InvestigationContext` (AppTest: before the alert, Live forward and back, "When the alert was raised", an account
  alert, no `LANL_OUT`).
- Verified: on main plus TV6's files, `python -m unittest discover -s tests` runs 187 tests and all pass (49 TV6); pytest
  runs the same 187. On the branch alone, 20 pass and 3 files skip. On the real data, the shell (`dashboard/app.py`)
  ran with TV5's two lines added in a scratch copy, through AppTest: V4 user U8946@DOM1 day 9 (23 hosts, C9945 first:
  "8 processes never run on C9945 before started within 3 min after U8946@DOM1 logged on from C17693 (day 9 10:11)"), V4
  host C9945, the clock moved back to day 9 12:00, V6 for C17693 at day 2 17:00 and day 9 11:00 (21 hosts, 9 groups),
  and both views without TV6's tables. There were no exceptions.

## 12. Before merging PR #6: team versions, counts-only reports, English docs (18/12)

The leader's review of PR #6 asked for these before the merge. The changes that depend on TV4's last commit
(`e14f2c8`) wait until TV4 is on main.

- Team versions. b1, b2 and b4 were rerun with the team's `requirements.txt` and `requirements-dashboard.txt` plus
  scikit-learn 1.9.1 and networkx 3.6.1 (duckdb 2.0.0, pandas 3.1.1, pyarrow 26.0.1, streamlit 1.68.0), into a separate
  data folder first and compared with the earlier run (duckdb 2.0.1, pandas 3.0.2) before replacing it. Every table has
  the same rows (each compared both ways, per day for the day folders: `clean/proc` 335,842,571, `logon_proc`
  100,879,723, `host_proc`, `proc_rarity`, `proc_new_flags`, `host_hour_proc`, `user_hour_proc`, `host_group`,
  `group_summary`, `c17693_hosts.csv`); every `checks.json` and report CSV is byte-identical; `b4_summary.json` is
  equal apart from timings. Only the Parquet bytes differ, so the sha256 in the three manifests and in the hand-off to
  TV2 changed; TV2's validator passes 58/58 days on the new files. b2 took 2,312 s with duckdb 2.0.0 against 134 s with
  2.0.1.
- b3 and b6 were not rerun here: they waited for TV4's merge. b3's manifest pointed to the sha256 of b2's earlier
  manifest until then; the rerun after the merge (§13) restored the link.
- Counts only in `reports/`, as the rest of the team: `c17693_hosts.csv` (534 hosts with their red team label) is
  written to `curated/tv6/` in the data folder; the 8 screenshots (6 of V6 and the process tab, 2 of V7) are kept with
  the slides, outside the repo, because they show host and account IDs and the V7 ones go stale with the b6 rerun.
- `requirements.txt` was main's again at this point; `networkx` was added after the merge (§13), and the run guide now
  needs only the team's two requirement files.
- Docs in English: `docs/tv6.md` and `docs/tv6-data-dictionary.md` translated (numbers checked line by line against
  the Vietnamese text). The notes for TV4, the hand-off for TV2 and the integration note for TV5 left the repo: they
  are messages to one person each, sent directly.

Change ledger
- `pipeline/run_logon_proc.py`: the per-host C17693 table goes to `<data>/curated/tv6/` (and into the manifest and the
  report's output table) instead of `reports/`. Nothing it computes changed.
- `reports/tv6/{clean_proc,logon_proc,machine_groups}/`: regenerated by the scripts (versions, timings, sha256 and the
  run's repo commit differ; every count is unchanged). `reports/tv6/handoff/`: regenerated, new sha256 only.
- Not changed: any parameter, SQL, model or evaluation code; b3 and b6 outputs and reports.
- Verified: on main (`868408a`) plus TV6's files, `python -m unittest discover -s tests` runs 199 tests in the team
  environment and all pass.

## 13. b3 and b6 on TV4's code on main (18/12)

TV4 reached main on 18/12 (`0f3b354`, then `dbf0a02`); main was merged into this branch (`82efc2e`). TV4's last commit
(`e14f2c8`) removed three look-aheads (one feature input, the z-score's peer rank, and one threshold ranked over the
whole evaluation period), so b3 and b6 were rerun on its code and its regenerated outputs, in the team environment.

- TV4's steps, in order: `run_features.py --source-mode clean --rebuild`, `score_anomalies.py`, `evaluate_q6.py`,
  `export_manual_review.py`, `review_evidence.py`, `apply_exclusions.py --apply-rules`, `evaluate_q6.py --suffix
  _post_review`: about 1 minute. `review_evidence.py` reads `clean/` and `curated/` next to `$LANL_OUT`; here they sit
  inside it, so it ran on a folder of links. The earlier `tv4/` folder was kept outside the repo.
- b3 needed no change to its model: same features (TV4's registry: 12 / 14 / 11 inputs), seeds, trees, window. It now
  reads TV4's code from this repo (`--src` and the separate copy of TV4's code are gone) and writes the seed scores per
  user-hour (`if_user_hour_seeds.parquet`, replacing the per-day `if_user_day_seeds.parquet`), because the new catch
  rule reads hours. 10/10 PASS, 990 fits, 287 s. Its manifest points to b2's current manifest again.
- b6 was ported to TV4's evaluation: `budget_curves(day_df, hour_df, key, methods, rt_first, unit, run_tag)` for every
  curve, and `alerting.causal_thresholds` with `first_alert_hour` for TV6's own tables (compare, proc gain, floor rules,
  diagnostics), so the IF and the z-score go through the same rule: X_d per day from days d-7..d-1, caught only by an
  hour at or after the first red team hour, latency in minutes.
- The floor of X_d. TV4 floors X_d at `MIN_SCORE = 1.0` because its hour tables keep only hours scoring >= 1.0. IF
  scores lie in (0, 1] (maximum 0.873), so with that floor the IF raises no alert at all. Decided with the user before
  the run: a `min_score` keyword on `causal_thresholds` and `budget_curves` (default 1.0, so TV4's numbers do not move:
  K4 and K4b recompute TV4's curves with max abs diff 0), and the IF passes 0 because its hour table keeps every hour.
  Label-free check: the IF's lowest X_d on days 4-30 at the key budgets is 0.595, so a floor of 0.5 would give the same
  lists.
- The IF has no score before day 4, so it has no X_d on day 4; no red team user-day falls on day 4.
- Removed: the diagnostic "a fixed number of alerts every day" (`per_day_budget.csv`). It ranked user-days within the
  day, which needs the whole day's scores: the look-ahead TV4 removed. The per-day X_d now plays that role.

Results: b3/b6 §3, rewritten with this run (and b3/b6 §0, §2 and §5 with its numbers). They replace the numbers of the earlier
rule, which used one threshold over the whole period and counted a catch on the day's maximum.

Change ledger
- `analysis/alerting.py`, `analysis/evaluate_q6.py` (TV4's files): new keyword `min_score` (default `MIN_SCORE`) on
  `causal_thresholds` and `budget_curves`. Defaults unchanged, so TV4's outputs are unchanged; tell TV4 on the PR.
- `analysis/evaluate_ml.py`: ported to TV4's API (above); IF `min_score = 0`; recall table adds alerts/day on days
  4-30, the early-only count and latency in minutes; K4, K4b and K5 compare every curve column; K6 checks the
  post-review day table; `--src` removed; the per-day ranking diagnostic removed.
- `analysis/isolation_forest.py`: `--src` removed; seed scores per user-hour. Models and parameters unchanged.
- `dashboard/views/host_groups.py`, `dashboard/views/process_tab.py`: the "User · Question · Decision" line is gone
  from the pages (leader, 18/12: it belongs to design, the report and the talk, not to an end-user page); the design
  notes in the docstrings stay.
- `requirements.txt`: `networkx==3.6.1` (A1 of the review, after the merge so it does not conflict).
- New `tests/test_evaluate_ml.py`: the floor keyword, the catch rule, the lists against `budget_curves`, and `main()`
  end to end on invented data, so a change in TV4's API fails a test instead of a real run.
- Not changed: IF features, models and parameters; budgets; TV4's feature, scoring and catch definitions; b1, b2 and b4
  outputs; red team data.
- Docs: this log's b3/b6 §0, §2, §3 and §5 carry this run's numbers (the earlier ones are gone, not kept next to them); the
  b1 and b2 round tables are in English.
- Verified by running: TV4's 7 steps; b3 10/10 PASS; b6 8/8 PASS (K4, K4b, K5 max abs diff 0); V7's loader
  (`dashboard/ml_overlay.load_ml_curves`) reads the new curves.

## 14. Alert time of the lists with the new-process features (19/12)

Leader's review of 19/12: the IF alerts that use the process features were raised up to 10 min too early. The proc
features of hour h count, for each logon of the hour, the new processes started in the 10 min after it
(`pipeline/run_logon_proc.py --window 600`, both ends included). A logon at the last second of the hour therefore
looks 10 min into hour h+1, so the hour's features are complete only 600 s after the hour ends. `budget_curves`
placed every alert at the end of the hour, the moment the hourly counts are complete; for these three lists that was
10 min before their inputs were known. The features themselves were already causal (a new process and its spread are
taken as known at its first start, `logon_proc_01_proc_new_flags.sql`); only the moment the alert can be raised was
wrong. The dashboard was not affected: the process tab already counts a logon only once its window has ended by the
clock (§9).

- Fix: the alert of `if_no_ntlm_proc`, `if_full_proc` and `if_no_ntlm_no_srchost_proc` is raised 600 s after the end
  of the hour, and the latency counts to then. The lists without proc features and the z-score keep the end of the
  hour.
- Effect, checked by comparing the curves before and after: every list's median latency with the proc features grows
  by exactly 10 min (at 20/day: no NTLM 33 -> 43 min, full 32 -> 42, source-host control 33 -> 43); everything else is
  unchanged (alerts/day, recall of user-days and events, early-only counts, X_d, IQR of latency), because the catch
  rule reads the hour, not the second. The lists without proc features and the z-score lines do not move.
- What it means: the proc features now cost 10 min on every alert, for a gain in recall that is not clear (§3). The IF
  without them alerts in 30-32 min, the z-score in 47 min.
- Also delayed by the same window, without effect on any number: the training data and X_d of day d use day d-1's last
  hour, complete at 00:10 of day d; the first alert of day d can come only at 01:10.

Change ledger
- `analysis/evaluate_q6.py` (TV4's file): new keyword `alert_delay_s` on `budget_curves` (default 0), added to the
  alert time and so to the latency. Default unchanged, so TV4's outputs are unchanged (K4 and K4b: max abs diff 0);
  tell TV4 on the PR.
- `analysis/evaluate_ml.py`: `PROC_WINDOW_S = 600` and `PROC_MODELS` (the three `*_proc` lists); `if_curves()` passes
  the delay to those lists, for the main curves and the seed curves; new check K7: the lists that wait are exactly the
  lists with proc inputs in the isolation_forest manifest, and the wait equals the logon_proc manifest's `window_s`;
  a note on the alert time in the report.
- `tests/test_evaluate_ml.py`: the delay moves only the latency, by exactly 10 min; the proc lists wait and the others
  do not.
- Not changed: IF features, models, scores and parameters (b3 not rerun: its outputs do not depend on the alert time);
  budgets; threshold and catch rule; TV4's features and scores; b1, b2, b4 outputs; red team data.
- Verified by running: b6 8/8 PASS (K4, K4b, K5 max abs diff 0; K7); before/after diff of `eval_if_curves.parquet`
  (only `median_latency_min` of the three proc lists changes, by +10.0 min); tests.

## 15. V6 and the process tab in the closed-loop SOC replay (19/12)

The leader's note of 19/12 (closed-loop SOC, `docs/soc-loop.md`, main `b8daf22`): the dashboard now replays the SOC's
cut-offs (accounts reset, hosts isolated), and every view must leave out the logons they blocked and show what is cut
off. TV6's part: V6 and the process tab; the Isolation Forest without the confirmed logons only if time allows; the
IF as a detector of the loop for V7 is the leader's.

- **V6:** the spread is built from the logons the session's run did not block (`spread_data.without_blocked`, the
  call V5 makes), so a host reached only through a blocked logon is not reached. Each reached host carries until when
  the SOC keeps it isolated at the clock (`soc.in_force_until`); the matrix boxes the cells that hold such a host (top
  left, across from the new-process dot, in the ink V5 draws its cut-offs in), the groups table has an "Isolated now"
  column, and a line over the matrix says, in V5's words, which of the spread's hosts (the start and the hosts its
  logons came from included) are isolated and which of its accounts reset, until when.
- **Process tab:** every logon count and table leaves out the logons the run blocked (DuckDB, `soc.register` and
  `blocked_sql`): logons into the host, logons followed by a new process, the last logon before a new process, and an
  account's hosts. Process Starts stay, as the replay removes logons only, so a new process whose logon was blocked
  stays, without a logon before it. A line under the title names the host's (and the account's) cut-offs in the
  period, from when to when, and how many logons into the host the tab leaves out; a bar along the top of the timeline
  shows how long each held, with a dotted line where it began.
- The views read the run as V5 does (`soc_replay.session_key` as a cache key, `run_for`), from `$LANL_OUT`, in the
  mode of the SOC switch. Until the replay's inputs exist, the run is None and both views are as before.
- The SOC line's wording sits once in `dashboard/page_text.py` (`LOCK`, `CUT_COLOR`, `held_until`, `soc_line`).

Checked on the real data with the real replay (`analysis/soc_inputs.py`, 0 FAIL; automatic team, budget 20: 11
actions, 35 logons confirmed):
- V6 on an alert on C17693 (day 4 08:00): at day 4 12:00 and day 5 06:00 the tree is the same with and without the
  SOC (17 hosts); at the end of day 6 it is 17 hosts with the automatic team against 44 without, because the team
  isolated C17693 at day 4 10:00 and its red team logons after that are gone for good. On the account alert A2
  (U1723@DOM1) the tree is the same in both modes (22 hosts), and the line names C17693 isolated until day 5 10:00.
- No reached host of any malicious alert's spread was isolated: the automatic team isolates source hosts only. The box
  in the matrix is for the analyst on duty, who isolates the hosts V6 points to.
- The process tab on C22409 (days 15-16) names its isolation from day 15 17:00 to day 16 17:00 and draws the bar; on
  account U737@DOM1 (day 6) it names the reset from day 6 10:00 to 11:00 and leaves out the 5 logons into C586 it
  blocked.

Not done in this round (done in §16): the Isolation Forest trained without the confirmed logons. The confirmed logons
depend on the run (mode, budget, decisions), and once the IF is a detector of the loop (the leader's part) its own
alerts decide what gets confirmed; how to train it inside the loop is to agree with the leader first. At budget 20
the automatic team confirms 35 logons, all red team.

Change ledger
- `dashboard/group_data.py`: `GroupStore.spread(..., run=None)` drops the blocked logons before the tree;
  `assemble(..., isolated=None)` adds `isolated_until` per host, `n_isolated` per cell; `group_table` adds
  `isolated_now`.
- `dashboard/views/host_groups.py`: the run from the session (`_soc_key`, `_soc_run`, part of `_spread`'s cache key);
  `soc_status()`; the box in `build_figure`; `legend_html(..., has_isolated)`; `groups_table(gt, soc_on)`; a "SOC"
  line in "How this view is built".
- `dashboard/process_data.py`: `run=None` on `host_activity`, `user_destinations` and `resolve_context`;
  `HostActivity.n_logons_blocked` (default 0); `cut_offs()`; `_kept()`.
- `dashboard/views/process_tab.py`: the run from the session (`_soc`, `_run`, in the cache keys); `soc_status()`;
  `build_figure(..., cuts=None)`; `_render_period(..., account=None)`; a "SOC" line in "How to read this tab".
- `dashboard/page_text.py`: `LOCK`, `CUT_COLOR`, `held_until`, `soc_line`.
- New tests: `tests/test_host_groups_soc.py` (7), `tests/test_process_tab_soc.py` (9): the blocked logons left out,
  the isolated hosts marked, the cut-offs listed and drawn, nothing changed without a cut-off, and both views as the
  shell opens them with a run in place of the replay.
- Not changed: the spread's rules, the machine-group map, the proc tables, the Isolation Forest, any number in
  `reports/tv6/`; nothing of the leader's (`soc_state.py`, `soc_replay.py`, `docs/soc-loop.md`).
- Verified by running: 290 tests OK; V6 and the process tab with the real replay in both modes (above); the box and the
  bar seen in screenshots.

## 16. The Isolation Forest without the logons the SOC confirmed (19/12)

The leader's note of 19/12, "if time allows": leave the confirmed logons out of the Isolation Forest's 7-day training
window (`soc.confirmed_as_of(run, now)`), as `docs/soc-loop.md` asks of every baseline (a detector that learns
"normal" from attack data takes later attacks for normal). The leader is adding the IF as a detector of the replay
(V7's closed-loop numbers); this gives that replay the scores, and measures the effect now, with V3's z-score queues
as the replay's detectors.

Decided before the run:
- **What leaves:** the user-hour (one input row) that holds a confirmed logon, from the first fit after its verdict:
  00:00 of day d, or 00:10 for the lists with the new-process features, as their last hour is complete only then
  (§14). The features are TV4's and are not recomputed without the logon; the row is the unit the forest learns from.
- **Only the touched fits are refitted:** a user-hour of day c lies only in the windows of days c+1..c+7. Every other
  day keeps b3's scores, and a refit with nothing left out must reproduce them exactly (F1) before any is used.
  Refitted scores are stored as float32, as b3 stores its own (F1 first failed at 3.0e-08 for that reason alone).
- **Runs:** the automatic team at each of V3's budgets (5-100), the policy's defaults; each list read at the run's own
  budget, three seeds, V7's two IF lists. Labels: only the replay's automatic verdicts and the evaluation read them.
- **For the replay:** `FeedbackScorer(lanl_out, data).hour_scores(run.confirmed)` (main list and seed from b3's
  manifest; loads in ~4 s, rescoring budget 20's confirmations takes ~4 s for 15 refits, a repeated call 0.05 s) and
  `until_stable(replay_with, scorer)`, which replays and rescores until a replay confirms exactly the logons the
  scores were trained without. A forest reads only verdicts given before it is fitted, and a verdict comes at least
  an hour after the hour it judges, so each round settles at least one more day: it ends.

Results (`reports/tv6/isolation_forest_feedback/report.md`; 5/5 checks PASS, 252 fits, 91 s):
- The automatic team confirms 26-35 logons (11-14 user-hours; at budgets 20 and 100, where `analysis/soc_inputs.py`
  checks it, all red team), first verdict day 4 08:00-10:00 (day 5 03:00 at budget 5); 8-15 of the 55 daily fits
  change per list, 43-60 rows left out in all.
- The scores barely move: on the refitted days the mean |score change| (0.0054-0.0058) is below the mean gap between
  seeds 0 and 1 on the same rows (0.0061-0.0069). Removing ~5 rows from a window of ~850,000 also changes which 256
  rows each tree samples, and that, not the rows' content, is most of the change.
- Over the three seeds, the feedback range overlaps b3's in 41 of 42 comparisons (user-days, events and alerts/day;
  2 lists x 7 budgets). The exception: IF + new processes at 25/day catches 76.5-78.0% of events with feedback against
  78.5-79.8% in b3, 1-2 points lower. The largest gap of the main seed, IF + new processes at 20/day, 60.0% -> 54.3% of
  user-days, sits inside b3's own range (53.7-60.0%). Alerts/day on days 4-30 move both ways (e.g. 38.6 -> 44.6 at
  15/day, 75.6 -> 67.3 at 25/day), as those days' X_d rests on only a few past days. No consistent effect: with no effect at all,
  two sets of three seeds fall apart in 2 of the 20 equally likely orderings, so 1 of 42 is no sign of one.
- What this means: with this attack and this policy, the attack hours are too few to teach the forest anything, so
  leaving them out is a matter of being right, not of better numbers. It would matter for an attacker who stays
  longer at a low rate, which LANL's labels do not show.

Change ledger
- `analysis/isolation_forest.py`: `create_proc_table`, `joined_frame`, `model_matrices` and `forest` taken out of
  `main()` unchanged, so the new module reads and fits exactly as b3 does. No output changed: F1 refits 17 days x 2
  lists x 3 seeds with the new functions and gets b3's stored scores exactly; b3 not rerun.
- New `analysis/isolation_forest_feedback.py`: `fit_time`, `confirmed_rows`, `CausalForest`, `load_inputs`,
  `load_base`, `FeedbackScorer`, `same_confirmed`, `until_stable`, and the comparison script (checks F1-F5).
- New `tests/test_isolation_forest_feedback.py` (6): with nothing confirmed it is b3's loop; a row leaves only the fits
  after its verdict (10 min later for the proc list); only touched days are refitted, each as a direct fit would;
  first verdict per user-hour; the fixed point is reached, and a replay with none fails.
- Not changed: b3's and b6's outputs, V7's lines, the IF's features, models and parameters, the budgets, the
  evaluation rule, the leader's replay (`dashboard/soc_replay.py`).
- Verified by running: the script on the real data (F1-F5 PASS); `FeedbackScorer` on the real data; tests.

## 17. Machine groups from past days only (19/12)

The review of 15/12 (`README_1512.md`, V6) noted that the machine groups are built from all 58 days; §8 kept the
fixed map and stated it as a host inventory, like a SOC's asset list. This round measures what that choice hides:
maps rebuilt every day from the past 7 or 14 days only, put through the same red team walk as the fixed map.

Design (as in `analysis/machine_groups_rolling.py`; labels are read only after every map is written):
- **Same method:** b4's parameters (resolution 3, seed 0, groups of >= 5 hosts, broad accounts above the 0.99
  quantile, taken over the window). The map of day d uses days max(1, d-W) to d-1, with W = 7 (the z-score's
  window) and 14: 4 maps x 57 days.
- **Two sources of look-ahead kept apart:** the server list rebuilt from the window with `dim_host`'s rule ("window
  servers": nothing from day d on), or `dim_host`'s list over all 58 days ("58-day servers").
- **Label-free first:** how a map changes from one day to the next: ARI between consecutive days against the ARI of
  two seeds on the same day (the algorithm's own noise), and the share of grouped hosts that move to another group
  (groups matched one-to-one by shared hosts).
- **Then b4's walk**, each event on its own day's map; R4 checks that on the fixed maps it gives b4's numbers. Maps
  compared on all new targets and on the targets that are in a group on every map.

Results (`reports/tv6/machine_groups_rolling/report.md`; 5/5 checks PASS, ~4 min):
- The past-days maps hold fewer hosts in groups (median 5,231 for 7 days and 6,983 for 14, against 11,497 on the
  fixed map), so fewer red team targets fall in a group: 56% of the new targets, against 72%.
- On the same events the lift is the same: 1.97 / 2.01 (7 / 14 days) against 1.97 for the fixed map, history from
  the start; 3.62 / 3.89 against 3.87, the same day. The hit rate is lower (75-76% against 83%), and so is the random
  baseline.
- The groups do not hold from one day to the next: ARI between consecutive days 0.51-0.53 (7 days) and 0.61-0.64
  (14 days), against 0.75-0.79 for two seeds on the same graph; 26-29% of grouped hosts change group every day, and
  of the hosts in a group on every full-window day about 80% move 4 times or more. ARI with the fixed map: 0.15-0.23.
- The 58-day server list does not help: the server list from the window puts slightly more targets in a group (56%
  against 52%) at about the same lift.

Added after seeing the results (19/12): **the red team's timing against the windows.** A W-day map of day d is the
map of all earlier days as long as d <= W + 1, and 587 of the 715 events (82%) fall on days 9-15. So the past-14-day
map is the map of all earlier days for 89% of the events, the 7- and 14-day maps are the same map up to day 8 (new
check R5: 0 of 14 day maps differ), and on the red team the two window lengths differ only from day 9 on. Both are
shorter than the history only from day 16 on, where 10 new targets have history from the start (47 the same day).
The report now says so and splits the walk by event day (`eval_by_period.csv`). On days 9-15, where the evidence
is, the lift with history from the start is 1.85 for the fixed map, 1.82 for 7 days and 1.87 for 14 days (here the
map of all earlier days); the same day, 3.29, 3.30 and 3.76. No earlier number changed: the earlier CSVs and the map
table are byte-identical to the first run.

What this means:
- The fixed map's look-ahead does not make V6's evidence look better: a map built from the past only gives the same
  lift. What the fixed map adds is coverage (more targets in a group) and a map that stays the same while the analyst
  works, which a daily map cannot give: a quarter of the hosts change group every day, more than the algorithm's own
  noise. So V6 keeps the fixed map, and its caption now says why. (Reversed the same day, §18: the question is
  what the analyst can know at the clock, not which map scores better.)
- The red team cannot tell 7 days from 14: almost all its events come before day 16. Only the label-free drift tells
  them apart, and it favours 14 days (steadier from day to day).

Change ledger
- New `analysis/machine_groups_rolling.py`, which reuses b4's `build_graph`, `communities`, `label_hosts` and `ari`
  unchanged: checks R1-R5; `curated/tv6/b4_rolling/host_group_by_day.parquet` (names hosts, data folder only);
  `reports/tv6/machine_groups_rolling/` (counts only).
- 19/12, after the results: `periods()`, check R5, the "When the red team acts" paragraph and the table by event day
  in the report, `eval_by_period.csv`. Rerun with paths relative to the repo root (the first run's manifest held a
  machine path).
- `dashboard/views/host_groups.py`: one sentence on the past-days maps in "How this view is built".
- Docs: the run line and its dependencies in `docs/tv6.md`; the table in `docs/tv6-data-dictionary.md`.
- Not changed: b4's map, parameters and outputs; V6's data and logic; any other report.
- Verified by running: the script on the real data (5/5 PASS; the earlier CSVs and `host_group_by_day.parquet`
  byte-identical to the first run); 296 tests OK.

## 18. V6 on the daily map from the past 14 days (19/12)

Decided by the user after §17: a map built from all 58 days shows the analyst groups shaped by logons that have not
happened yet at the clock. That is a leak whatever the scores say: the question is whether V6 reads the data as the
analyst would have it, not which map scores better. So V6 now reads the daily maps of §17.

What V6 reads:
- **At the clock on day d, the `past 14 d, window servers` map of day d:** built at 00:00 of day d from days
  max(1, d-14) to d-1, its server list included, so it uses nothing from day d on. Day 1 has no map: every host is
  ungrouped. A host with no logon in those 14 days is not on the map, so it is ungrouped too.
- **Why 14 days:** the red team cannot tell 7 from 14 (§17); 14 is steadier from one day to the next (next-day ARI
  0.61 against 0.51), and for most red team events it is the map of all earlier days.
- **What follows from the map:** group sizes ("Hosts in group", the cumulative hosts to isolate) are that day's.
  The caption under the time choice names the map ("day 9's map, built from days 1-8"), and "How this view is built"
  says that the map changes every day, so a group's name holds for one day only. The red team expander quotes the
  same-day evaluation of these maps by groups touched (1: 50% against 1% at random; 2-3: 47% against 6%; 4-10: 69%
  against 11%; > 10: 67% against 30%) in place of the days 31-58 map's. The numbers come from the new
  `b4_rolling_summary.json`, written by the rolling script next to its maps.

What changes for the analyst (real data, 6 h after each alert is raised): C17693 on day 4 08:00, 5 of the 17
reached hosts in 5 groups, 318 hosts to isolate (fixed map: 7 of 17, 684 hosts); account U1723@DOM1 at the same
time, 3 of 22 in 3 groups, 214 hosts (fixed: 4 of 22 in 2 groups, 296); C17693 on day 9 10:00, 41 of 82 in 21
groups, 1,222 hosts (fixed: 57 of 82 in 18 groups, 2,917). Fewer reached hosts fall in a group, and the groups to
isolate are smaller.

Change ledger
- `dashboard/group_data.py`: `MAP_DAYS` (14) and `MAP`. `REQUIRED` now lists `curated/tv6/b4_rolling/`
  (`host_group_by_day.parquet`, `b4_rolling_summary.json`) in place of b4's three files. New `GroupStore.maps` and
  `windows`, `map_on(day)` and `day_of()`; `group_summary(day)` is now a method (it was a frame). `spread()` uses the
  map of the clock's day and sets `Spread.map_day` and `map_window`, and `evidence()` defaults to `MAP`.
- `dashboard/views/host_groups.py`: `map_note()` in the caption; group sizes from that day's map; the machine-group
  line in "How this view is built"; the evidence text and its caption; the missing-inputs message; the docstring.
- `analysis/machine_groups_rolling.py`: writes `b4_rolling_summary.json` (counts only, after the labels, as
  `b4_summary.json` is), and the docstring and report say which maps V6 reads. Rerun: every number and the map table
  are identical.
- `analysis/machine_groups.py`: comments only (V6 no longer reads its map; the map fixes the method and the
  parameters). Not rerun: nothing it writes changes.
- Tests: `tests/test_group_data.py` now writes daily maps (two days with different maps, plus another map V6 must
  not read) and the rolling summary. Two new tests: the map of the clock's day is used, and a day without a map
  leaves every host ungrouped. The page test checks the map note, and `tests/test_host_groups_soc.py` uses
  `store.group_table`.
- Docs: `docs/tv6.md`, `docs/tv6-data-dictionary.md`, and a pointer at the end of §17.
- Not changed: the spread tree, the new-process flag, the SOC parts, b4's outputs, the maps themselves (same
  sha256), and every number in `reports/tv6/`.
- Verified by running: 298 tests OK; V6 on the real data (`GroupStore`, and the page in Streamlit's AppTest on days 2
  and 9, no exception); on every map the group sizes equal the hosts listed (0 differ).
- For the app: V6 now needs `curated/tv6/b4_rolling/` in its data folder. Build it with
  `analysis/machine_groups_rolling.py` (~4 min, after `analysis/machine_groups.py`); until then V6 names what is
  missing.

## 19. V6 on V5's start and SOC line; busy hosts last in the process tab (20/12)

Asked by the leader after the merge of #11, so that V3, V5 and V6 look alike in the slides' screenshots. Main
(`ff2b4b1`) has V5's start as `choose_start(root, key)` (`dashboard/views/spread_graph.py`) and its SOC line as
`spread_data.soc_words`.

What changes in V6:
- **The start, when no alert from the queue is followed:** `choose_start(LANL_OUT, "v6")` replaces the "Host or
  account" box and the "Alert day" / "Alert hour" boxes. The analyst picks a red team example (evaluation) or any
  host or account seen in a logon up to the clock. They see it live from day 1, or as it stood at one of the replay's
  alerts on it. Live has no alert (`t_alert` None): the tree starts at the first second of the data and
  follows the clock, as in V5. `GroupStore.spread` and `render_spread` take `t_alert` None for it, through the new
  `group_data.tree_start()`. The caption says "Spread from day 1 00:00 (the first second of the data)". The Show
  choice sits in V5's row, once: when the start fixes it, V6 draws no second one.
- **The SOC line:** `soc_status` now returns `soc_words(run, now, hosts, accounts, sp.t0, noun="spread")` in
  `soc_line`. It names the cut-offs of the spread's hosts and accounts since the spread's start: those in force with
  their end time, then the lifted ones with their start and end times. It replaces "The spread leaves out the logons
  its cut-offs blocked". "How this view is built" still says that the spread leaves out the logons the cut-offs
  blocked. Before, the line named only what was cut off at the clock.

What changes in the process tab (the leader left this one to us). Opened for an account, the tab ranked the
account's hosts by its logons followed by a new process. On a shared server, almost every logon is followed by
some new process, so the servers came first. U748@DOM1 over days 1 to 4 opened on C528 (424,499 logons from all
accounts in 3.5 days, ~842 per 10 min). Just below, the tab then said that a new process there cannot be tied to one
logon. Now a host with more than `BUSY_LOGONS` = 20 remote logons per 10 min on average in the period, from all
accounts, comes last.
- **Why 20:** it is the number the tab already used for "cannot be tied to one logon": a logon every 30 s. It comes
  from that reasoning, not from the labels. On the data it falls in a wide gap: U748@DOM1's 10 shared servers take
  370-960 per 10 min, its other hosts 0-4.
- **Where:** `ProcessStore.user_destinations` returns `logons_per_10min` and `busy` and sorts busy hosts last. So a
  V3 alert on an account (`resolve_context`) also opens a host that is not busy first. The caption names how many
  hosts went last and why.
- Result: U748@DOM1, days 1 to 4 at day 4 12:00, now opens on C721 (146 logons into it from all accounts), with the
  10 servers at the end of the list of 64 hosts.

Change ledger
- `dashboard/group_data.py`: `tree_start()`; `GroupStore.spread` takes `t_alert` None; docstrings.
- `dashboard/views/host_groups.py`: `render()` uses `choose_start`; `render_spread` takes `t_alert` None, `controls`
  and `show`; `_spread` uses `tree_start`; `soc_status` uses `soc_words`; `flagged()` also words a step; the "How this
  view is built" bullets and the docstring.
- `dashboard/page_text.py`: `held_until` removed (V6 was its only user); `soc_line`'s docstring.
- `dashboard/process_data.py`: `BUSY_LOGONS`; `user_destinations` counts every account's logons into each host
  and ranks busy hosts last; `resolve_context`'s docstring.
- `dashboard/views/process_tab.py`: the busy-host note uses `BUSY_LOGONS`; the captions and the host picker's help
  say that busy hosts come last.
- Tests: `tests/test_host_groups_soc.py`: the SOC line test follows the new words (in force, lifted since the
  start, lifted before it, outside the spread, nothing yet). There are two new page tests: V5's start live from
  day 1, and at an alert when the replay has none. `tests/test_group_data.py`: the tree without an alert starts on
  day 1. `tests/test_process_data.py`: a busy host comes last, also for a V3 account alert, and is back on top over a
  longer period where it is not busy.
- Not changed: the tree, the groups, the new-process flags, every table in `curated/tv6/` and every number in
  `reports/tv6/`.
- Verified by running: 311 tests, 1 failure. The failure is
  `test_spread_graph_soc...test_live_shows_everything_since_day_1_less_what_the_soc_blocked`, already failing on
  main `ff2b4b1` before these changes: V5's test meets the SOC host queue of #12. Real data in Streamlit's AppTest,
  no exception. C17693 live at day 9 12:00 reaches 78 hosts in 21 groups (1.2 s); at its alert raised day 9 10:00, 14
  hosts; the red team example works. With the automatic team at day 9 12:00, the line reads "nothing in this spread is
  cut off now; earlier, C17693 isolated from day 4 10:00 to day 5 10:00, U620@DOM1 reset from day 7 12:00 to day 7
  13:00, ... and 3 more". The process tab for U748@DOM1 is as above.

## 20. The process tab on the demo path: order, zoom, speed (20/12)

The leader raised three points after #14, since V4 is on the C17693 demo path.

1. **Order:** the timeline listed its rows by time. A host's first days of process data are all warm-up, so the
   gray rows from day 1 filled the first screen, cut in half at the left edge. Now the rare new processes (category
   local) come first, then the widespread and warm-up ones, each group by time. Over the whole period the marks are
   no longer clipped at the axis ends (`cliponaxis` off: every mark lies in the period, so none is drawn outside it).
   The axis still stops at the clock.
2. **Zoom:** `focus_range` started at the first new process of any kind, warm-up included, so the zoom covered
   nearly the whole period. The function then returned None and "Around the new processes" never showed. Now it zooms
   on the rare ones only, and the choice is renamed "Around the rare new processes". In the zoom, only the processes
   that started in it get a row. The others are all widespread or warm-up, since the zoom holds every rare one; the
   note counts them ("100 more widespread or warm-up processes are not drawn in this range; the table lists all").
   The table is unchanged and still lists every process by time.
3. **Speed:** with the automatic SOC team, each "+1 h" took ~4.9 s on V4 for U748@DOM1 at day 9, with the
   "Process activity" expander closed or open (measured in the app with headless Chrome). Two causes:
   - The SOC filter (`_kept`) put `soc_state.blocked_sql` on every logon. That is four `EXISTS` tests with time
     ranges joined by `OR`, so DuckDB tests each logon against every cut-off. Since #14, `user_destinations` also
     counts every account's logons into the account's hosts, and on the shared servers that is hundreds of
     thousands of logons: 3.4-3.8 s per call.
     Now `_kept` runs `blocked_sql` once, on the few logons it can mark: those by a reset account, from or to an
     isolated host, or in the second of an eradicated logon. These are found by equality. It keeps the blocked ones
     in a table of the cursor's own (`soc_blocked`), and the condition looks a logon up there. The definition of
     "blocked" is still the leader's `blocked_sql`, run unchanged.
   - Streamlit runs an expander's contents even when it is closed. V4's call (`dashboard/views/entity_profile.py`,
     the line the leader wired in #8) is now a lazy expander: `st.expander(..., on_change="rerun")` and its `.open`
     (Streamlit 1.68). The tab runs only while it is open. It still closes when V4 has no entity in a run (after a
     change of profile type), as before.

Measured on the real data:

| | before | after |
|---|---|---|
| `user_destinations`, automatic team, 5 accounts | 3.38-3.80 s | 0.10-0.28 s |
| `host_activity`, 5 hosts (C528 the busiest) | 0.06-0.67 s | 0.09-0.34 s |
| V4 "+1 h", U748@DOM1, day 9, expander closed | 4.85-4.99 s | 0.45-0.65 s |
| V4 "+1 h", same, expander open | 4.81-5.00 s | 0.67-0.75 s |

Every result is identical to the old filter's: `user_destinations` for U748@DOM1, U8946@DOM1, U620@DOM1 and
U1723@DOM1, and `host_activity` for C17693, C528, C721, C2519 and C1065, all with the automatic team's run (9 actions,
664 eradicated logons). Note for the demo: C17693 itself has no process data in days 1-9 ("unknown, not quiet").
The tab shows something on the hosts the spread reached, such as C9945.

Change ledger
- `dashboard/process_data.py`: `_kept(cur, run, alias, d_lo, d_hi)` as above; `host_activity` and
  `user_destinations` pass their days.
- `dashboard/views/process_tab.py`: `build_figure` changes the row order, sets `cliponaxis` and keeps only the rows
  in the zoom; `focus_range` uses the rare rows only; `AROUND` becomes "Around the rare new processes"; the notes
  under the chart.
- `dashboard/views/entity_profile.py` (V4, not TV6's file): the "Process activity" expander is lazy. That one call
  site only.
- Tests: `tests/test_process_tab.py`: rare rows come first even when warm-up comes first in time; marks are not
  clipped over the whole period and are clipped in a zoom; a zoom keeps only its rows; the zoom covers the rare ones,
  a late widespread one leaves it as it was, a late rare one stops it, and nothing rare gives no zoom.
  `tests/test_process_tab_soc.py`: on every fixture logon, `_kept` agrees with `blocked_sql` (a reset, a host
  isolated as source and as target, an eradicated logon: 5 of 6 blocked).
- Not changed: every table in `curated/tv6/`, every number in `reports/tv6/`, `soc_state.py`.
- Verified by running: 313 tests OK. On the real data, the comparison and timings above, and the app in headless
  Chrome (U748@DOM1 in the zoom and over the whole period, C17693), no exception.

## 21. The process tab: an account new here (20/12)

The leader asked for a second signal in the process tab, for the demo at day 4 09:00: a human account
(`acct_kind = 'user'`) runs its first program on a host within 10 min after that same account logged on remotely to the
host. The tab showed only processes new to a host. This signal shows the step right after an attacker gets in: an
account starts using a host it had not used before. Rules from the leader: use only data up to the clock and leave out
the logons the SOC blocked, as the rest of the tab does; keep `WARMUP_DAYS = 3` with no new parameter and show warm-up
ones in gray; precompute a small table of times only (no counts) and read the rows with `first_time <= now`.

**Table.** `curated/tv6/account_first_run.parquet` (`pipeline/run_account_first_run.py`,
`pipeline/curated/proc_03_account_first_run.sql`): one row per (host, human account), `comp, user, first_time`,
34,786 rows, 249 KB, built from `clean/proc` in about 2 s. The tab ties each first run to the account's own logon at
the clock, so nothing that depends on the clock or the SOC replay is stored. Checks F1-F5 PASS (a recount, no
duplicates, a Start at each first time and none before it, human accounts only). The leader's counts come out the
same (F6, F7): 34,786 first runs, 465 of them within 600 s after the account's own remote logon into the host (8.0 a
day over the network). Of those 465, 100 fall in the host's warm-up (F8). F10 reads the labels only after the table is
written: 9 of the 465 follow a red team logon of the same account into the host, 2 of them in warm-up.

**In the tab** (`ProcessStore.account_firsts`, the same query for a host and for an account):
- The timeline has a lane "Account new here ▸" under "Last logon before ▸". Each account is a diamond with its name
  next to it, and the logon it followed is in the logon lane ("Followed by: first program of U… here"). After the
  host's warm-up the diamond is teal (`#0d9488`), a hue the tab did not use yet. It passes the dataviz skill's palette
  check next to the blue and amber already on the chart, also for colour-blind readers. The team's `style.TEAL` fails
  the check's chroma floor (it reads as gray). In the warm-up the diamond is open and gray, like the warm-up processes.
- Title: an account new here after warm-up is named, "U34@DOM1 ran its first program on C1183 within 4 min after it
  logged on from C606 (day 4 09:04)". It comes first unless a logon was followed by rare new processes. When it
  followed the same logon as the title's processes, the title adds "and U8946@DOM1 had never run a program on C9945
  before". Accounts in warm-up stay out of the title, as warm-up processes do. The subtitle gives the keys with counts.
- The zoom ("Around the rare new processes and accounts") also covers accounts new here after warm-up.
- A tab "Table: accounts new here" appears when there is one. Opened for an account (V4 user profile, V3 user alert),
  the caption names the hosts the account was new to, the latest first.
- Without the table the tab still works and says how to build it.

**Checked on the real data.**
- All 465 signals come out the same as a direct computation: once without the replay, and once with the automatic
  team, where the logons are marked by `soc_state.blocked_sql` itself.
- With the automatic team, 7 of the 465 drop out: their logons were blocked. All 7 are red team logons from C17693 on
  days 9-16 (C9945 and C10577 by U8946@DOM1, C2091, C2519 twice, C636, C685).
- Cost: 0.01-0.04 s per host or account, 0.04-0.07 s with the automatic team, and C528 is still 0.3 s.
- The demo at day 4 09:00: the V3 alert on U1723@DOM1 (hour 8, from C148, top destination C17600). U1723@DOM1 ran its
  first programs on C17600 at 08:30:20, 92 s after it logged on from C148 (a host the red team reached on day 3). On
  day 4, C17600 is on its 3rd day of process data (host age 2), so the mark is gray. From V4's user profile the caption
  reads "Account new here: U1723@DOM1 ran its first program on 11 hosts within 10 min after logging on to that host,
  all in their first 3 days of process data (warm-up); the latest on C17600 (day 4 08:30)". The tab still opens on
  C1003 first (the order of the account's hosts is unchanged); C17600 is in the host picker.
- The first one after warm-up comes soon after: U34@DOM1 on C1183 at day 4 09:07, 3.5 min after its logon from C606;
  it is not labelled red team.

Change ledger
- New: `pipeline/curated/proc_03_account_first_run.sql`, `pipeline/run_account_first_run.py`,
  `reports/tv6/account_first_run/` (report.md, checks.json, manifest.json, by_day.csv: counts only, no host names).
- `dashboard/process_data.py`: `OPTIONAL` (`account_first_run`), `ACCOUNT_LABELS`, `ACCOUNT_COLUMNS`,
  `HostActivity.account_firsts` (None without the table), `ProcessStore.account_firsts` and `_account_firsts`
  (reuses `_kept`, the same SOC filter as the rest of the tab).
- `dashboard/views/process_tab.py`: the lane, the marks and the logons they followed in `build_figure`; `finding`;
  `focus_range`; `AROUND` renamed; the accounts table; `account_note` in the captions for an account; the line in "How
  to read this tab"; the note when the table is missing.
- Tests: `tests/test_process_data.py` builds the table in the fixture with the pipeline's SQL. New tests: the inclusive
  600 s window, the clock, a logon by another account or outside the window, two sources in one second, warm-up,
  the missing table. `tests/test_process_tab_soc.py`: a blocked logon removes the account. `tests/test_process_tab.py`:
  the lane and marks, the title in each case, the zoom, the caption for an account, the tab in V4 with and without
  the table.
- Docs: `docs/tv6.md` (run table, dependency, dashboard row), `docs/tv6-data-dictionary.md` (b2 section 6).
- Not changed: every other table in `curated/tv6/`, every other number in `reports/tv6/`, `soc_state.py`, the
  order of the account's hosts.
- Verified by running: 323 tests OK. Real data in AppTest (C17600, C1183, C9945 with and without the automatic team,
  C528, U1723@DOM1, U8946@DOM1), no exception, and screenshots in headless Chrome.
