# TV6 data dictionary (proc, proc x auth, Isolation Forest, machine groups)

Merged on 13/12 from the per-step files (oldest step first). Paths are the repo paths.

---

## Data dictionary – proc (TV6's part, for TV3 to merge into the shared data dictionary)

- **Owner/steward:** TV6
- **Produced by:** `pipeline/run_clean_proc.py` + `pipeline/clean/proc_01_start_only.sql`, `proc_01_host_proc.sql`, `proc_02_proc_rarity.sql`
- **Source:** `data/processed/out/proc` (Parquet from the leader's `convert --only proc`, 426,045,096 rows, 58 days)
- **Checks:** `reports/tv6/clean_proc/report.md` (24 PASS, 0 FAIL); lineage and sha256 in `reports/tv6/clean_proc/manifest.json`
- **Time:** relative seconds, like every LANL file; day `d = (time - 1) div 86400 + 1` (day 1 = seconds 1..86400)
- **Rerun:** byte-identical files with the same library versions (tried twice). Rerun on 18/12 with the team's versions
  (duckdb 2.0.0, pandas 3.1.1): the same rows in every table, other Parquet bytes, so the sha256 in the manifest changed

## 1. proc_clean (clean layer, loaded into HDFS)

`data/clean/proc/day=N/data_0.parquet`, 58 files, 335,842,571 rows, 685 MB (zstd). Each file is sorted by `(comp, time)`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `time` | int64 | When the process started (relative seconds) | 5402 |
| `comp` | string | Host running the process | C1 |
| `user` | string | Account running the process, `name@domain`, kept as in raw | `C1$@DOM1`, `U66@DOM1`, `LOCAL SERVICE@C1` |
| `proc` | string | Anonymised process name (P + number), 62,938 names | P10 |
| `acct_kind` | string | `machine` (C…$), `user` (U…), `service` (LOCAL SERVICE, NETWORK SERVICE, SYSTEM) | machine |
| `day` | int | Hive column from the folder name `day=N`, not stored in the file | 9 |

Cleaning rules:

| Rule | Rows | Reason |
|---|---|---|
| Keep only `Start`, drop the `start_end` column | drops 90,202,525 End | There are only 90 million End against 336 million Start, so durations cannot be computed (round 10) |
| Keep every kind of account | no row dropped | Plan, round 10: do not filter processes by the logged-on account; only about 10% of the processes after red team logons run under that same account |
| Nulls, "?", duplicate rows, name format, time outside its day | 0 rows of each | Checked on all 58 days (K12–K18), nothing to fix |

**Differs from the clean auth layer (TV3 b1):** auth drops machine accounts and SYSTEM, proc keeps them. Anyone joining proc with auth needs to know this: filtering `acct_kind = 'user'` leaves only 10.4% of the Starts.

`acct_kind` split: machine 86.60% (290,842,155), user 10.42% (34,986,891), service 2.98% (10,013,525). SYSTEM appears only on 6 End rows, so it is not in clean.

## 2. host_proc (curated layer): processes per host

`data/curated/tv6/host_proc.parquet`, 1,806,662 rows, one per (host, process) pair, 11,959 hosts.

| Column | Type | Meaning |
|---|---|---|
| `comp`, `proc` | string | Key |
| `first_time`, `last_time` | int64 | First and last Start of this process on this host |
| `first_day`, `last_day` | int64 | Days of those two times |
| `n_starts` | int64 | Number of Starts |
| `n_days` | int64 | Days with a Start |
| `n_users` | int64 | Distinct accounts that ran it on this host |
| `host_first_day` | int64 | First day the host has any Start |

Used by b2: a Start is a "process new on the host" when `time = first_time` of its pair.

## 3. proc_rarity (curated layer)

`data/curated/tv6/proc_rarity.parquet`, 62,938 rows, one per process.

| Column | Type | Meaning |
|---|---|---|
| `proc` | string | Key |
| `n_hosts` | int64 | Hosts that ever ran this process |
| `n_starts`, `n_days`, `n_users` | int64 | Starts, days, accounts |
| `first_time`, `first_day` | int64 | First seen anywhere in the network |

Distribution: 39,590 processes (63%) run on a single host but make up only 0.37% of the Starts; 373 processes run on more than 500 hosts and make up 84.7% of the Starts.

This table counts over all 58 days, so since 16/12 V4's process tab no longer reads it: the number of hosts that have
run a process is counted up to the clock's "now" from `proc_new_flags` (each row is the first Start of a process on a
host; at the end of day 58 it equals `n_hosts` here, checked for all 62,938 processes).

## 4. Known limits

1. **No process duration** (End is missing).
2. **Anonymised process names:** only rarity or novelty can be judged, not what the program is.
3. **34 machine accounts run on a host with another name** (5,764,266 Starts, 1.98% of machine-account Starts). Each account is on exactly one host; 98% is `C3552$` on `C15888` (days 28–58), and `C15888` has no Start under its own account `C15888$`. The host seems to have a name different from its machine account. Kept as is; do not map "machine account" to "host name" by dropping the `$`.
4. **Warm-up of "new process":** on a host's first day 100% of pairs are new, on its 2nd day 19%, on its 3rd day 11%. After the first week about 1–12% a day remain, with age 14 days at 22% because of the day-15 rollout (`reports/tv6/clean_proc/warmup_by_host_age.csv`). b2 must drop each host's own warm-up window, not only days 1–3 of the whole dataset.
5. **Rollouts:** on some days a new process appears on thousands of hosts at once (day 15: about 134 thousand new pairs). On hosts older than 7 days, 51.7% of new pairs are of this kind (K30). b2's "new process" feature should separate "new on the host but common in the network that day" from "new and rare".
6. **One host has only End:** it is in raw (11,960 hosts) but not in clean (11,959 hosts).

---

## Data dictionary – TV6 b2 (proc joined with auth; for TV3 to merge into the shared data dictionary)

- **Owner/steward:** TV6
- **Produced by:** `pipeline/run_logon_proc.py` + `pipeline/curated/logon_proc_00_logons.sql` … `logon_proc_07_user_hour_proc.sql`
- **Checks:** `reports/tv6/logon_proc/report.md` (12 PASS, 0 FAIL); lineage and sha256 in `reports/tv6/logon_proc/manifest.json`
- **Auth:** TV3's clean layer (`<LANL_OUT>/clean/auth`, `pipeline/run_clean_auth.py`, commit `0abb087`), LogOn only, source host different from destination (`logon_proc_00_logons.sql`). Before 10/12 a stand-in was used (HUMAN_OK filter on raw auth); moving to the clean layer gave byte-identical results.
- **Parameters:** a 600-second window after the logon (as TV1), a 3-day warm-up counted per host.
- **No labels** in these tables; an evaluation joins `redteam` itself.

## 1. proc_new_flags (curated): extends b1's host_proc

`data/curated/tv6/proc_new_flags.parquet`, 1,806,662 rows, one per (host, process) pair. Every column uses only what is known at `first_time` (no look-ahead).

| Column | Type | Meaning |
|---|---|---|
| `comp`, `proc`, `first_time`, `first_day`, `host_first_day` | | As in `host_proc` |
| `host_age_days` | int64 | Days from the host's first day with proc data to the day this process first appears on it |
| `n_hosts_new_24h` | int64 | Hosts on which this process first appeared in the 24 hours up to `first_time` (this host included). Large = software rollout |

## 2. logon_proc (curated): the joined event table

`data/curated/tv6/logon_proc/day=N/data_0.parquet`, 58 files, 100,879,723 rows, 536 MB. One row per logon; the `n_*_10m` columns count the Starts on the **destination host** in [time, time + 600 seconds], both ends included, also when the window crosses midnight.

| Column | Type | Meaning |
|---|---|---|
| `time`, `src_user`, `src_comp`, `dst_comp`, `auth_type`, `logon_type` | | From TV3's clean auth layer |
| `day` | int | Hive column from the folder |
| `dst_proc_day` | int | 1 if the destination has at least one Start that day; 0 makes every count column NULL (unknown, not 0). 0 for 9.66% of logons |
| `n_proc_10m` | int64 | Every process start |
| `n_new_10m` | int64 | Processes seen for the first time on the host (TV1's definition) |
| `n_new_mature_10m` | int64 | As above, and the host already has ≥ 3 days of proc data |
| `n_new_lt10_10m`, `_lt50_`, `_lt100_`, `_lt500_` | int64 | As above, and the process newly appeared on < 10 / 50 / 100 / 500 hosts in 24 hours (not a rollout). All 4 kept for comparison; no cut-off chosen yet |
| `n_same_user_10m` | int64 | Processes run under the account that just logged on |

## 3. host_hour_proc (curated): new-process features per host-hour (b2's output in the plan)

`data/curated/tv6/host_hour_proc.parquet`, 7,989,634 rows. `hour = (time - 1) div 3600` counted from the start of the dataset, `day = hour div 24 + 1`.

| Column | Meaning |
|---|---|
| `comp`, `hour`, `day` | Key |
| `proc_day` | 1 if the host has a Start that day; 0 makes the 4 process columns NULL |
| `n_starts`, `n_new`, `n_new_mature`, `n_new_lt100` | Starts in the hour, new processes (levels as above) |
| `n_logons_in`, `n_logons_in_covered`, `n_users_in` | Remote logons to the host, those with proc data, distinct users |
| `n_logons_new_mature`, `n_logons_new_lt100` | Logons to the host followed within 10 minutes by a new process |

## 4. user_hour_proc (curated): PROPOSAL for TV4's user-hour table (b3's input)

`data/curated/tv6/user_hour_proc.parquet`, 6,384,239 rows, key (`src_user`, `hour`). Remote logons only; TV4 left-joins it and decides how to fill missing rows. Key and columns to be agreed with TV4.

| Column | Meaning |
|---|---|
| `n_logons_remote`, `n_logons_covered` | Remote logons in the hour, those with proc data on the destination |
| `n_logons_new_mature`, `n_logons_new_lt100` | Logons whose destination ran a new process within the next 10 minutes |
| `n_dst_new_mature` | Distinct destinations with a new process |
| `n_logons_same_user` | Logons followed by a process run under that same account |

## 5. c17693_hosts.csv (data folder only, not committed)

`data/curated/tv6/c17693_hosts.csv`, 534 rows, one per host that C17693 logged on to: `comp`, `labelled` (a red team
destination), `has_proc`, `n_logons`, `n_logons_new_mature`, `n_logons_new_lt100`, `first_day`, `last_day`. It names
hosts and carries the red team label, so it stays in the data folder; `reports/tv6/logon_proc/report.md` has its counts.

## 6. account_first_run (curated): when each human account first ran a program on each host

`data/curated/tv6/account_first_run.parquet`, 34,786 rows, one per (host, human account). Built by
`pipeline/run_account_first_run.py` + `pipeline/curated/proc_03_account_first_run.sql` from `clean/proc` alone, after
b2 (b1 replaces the whole `curated/tv6` folder, so rerun it after b1); checks in
`reports/tv6/account_first_run/report.md` (7 PASS, 0 FAIL).

| Column | Type | Meaning |
|---|---|---|
| `comp` | varchar | Host |
| `user` | varchar | Human account (`acct_kind = 'user'`, U... names); machine and service accounts are left out |
| `first_time` | int64 | The account's first process Start on the host. Known from that second on |

Times only, no counts: the process tab (V4) ties each first run to the same account's remote logon into the host in the
600 seconds before it, at the dashboard's clock and without the logons the SOC replay blocked ("account new here"). In
the 58 days, 465 of the 34,786 first runs follow such a logon (8.0 a day over the network), 100 of them in the host's
3-day warm-up (shown gray).

## 7. Known limits

1. Depends on TV3's clean layer: if TV3 changes its cleaning rules, rerun b2 (checks K1–K2 flag a change in row counts).
2. The signal alone is too noisy: about 5,000 logons a day are flagged (spread < 100), against 158 alerts a day for the floor rule. Use it as a feature or as context, not as an alert of its own.
3. The "spread < K hosts" cut-off is not settled: K = 100 gives the highest red team/normal ratio, but choosing a cut-off with the labels is tuning on the labels; settle it in b6 with TV4's curves.
4. 14 red team events are not in auth (D2), so they never appear in these tables.

---

## Data dictionary: TV6 b3 (Isolation Forest) and b6 (V7 ML line)

Produced by `analysis/isolation_forest.py` and `analysis/evaluate_ml.py`. Paths are relative to the TV6 data root (`--data`):
the team's `LANL_OUT`, next to the team layers, unless `LANL_DATA` points to a separate copy. Time is LANL relative seconds;
`day = (time - 1) div 86400 + 1`, `hour_bin = (time - 1) div 3600`, `hour_of_day = hour_bin mod 24`.

Inputs: TV4's `<LANL_OUT>/tv4/features_user_hour.parquet` (TV4's code on main, `dbf0a02`,
`analysis/run_features.py`) and TV6 b2's `curated/tv6/logon_proc`. Labels are not in any b3 table; b6
joins them at evaluation time with TV4's `attach_redteam_labels`.

## Models

| Model | Inputs (TV4 registry set + TV6 proc features) |
|---|---|
| `if_no_ntlm` | TV4 `no_ntlm` (12 features) |
| `if_no_ntlm_proc` | TV4 `no_ntlm` + 3 proc features. **Main model, the ML line on V7** |
| `if_full` | TV4 `full` (14) |
| `if_full_proc` | TV4 `full` + 3 proc features |
| `if_no_ntlm_no_srchost` | TV4 tags in both `no_ntlm` and `no_srchost` (11): control for the attacker's single source host |
| `if_no_ntlm_no_srchost_proc` | the same + 3 proc features |

Each model is refitted for every day d = 4..58 on days d-7..d-1 only (scikit-learn `IsolationForest`,
100 trees, 256 rows per tree, seeds 0, 1, 2; seed 0 is the main run). TV4 INTEGER counts and
`proc_n_dst_new` are log1p-transformed before fitting.

## `curated/tv6/b3/if_user_hour.parquet`

One row per (account, hour) on days 4..58 that has at least one remote human logon: 6,096,663 rows,
exactly TV4's `features_user_hour` rows on those days.

| Column | Type | Meaning |
|---|---|---|
| `user_id`, `day`, `hour_of_day`, `hour_bin` | key | as TV4 |
| `primary_src_comp`, `top_dst_comp` | context | TV4's context columns (never model inputs) |
| `n_logons_remote` | int | remote logons by the account in the hour (equals TV4 `n_logon_success`, check K3) |
| `n_logons_covered` | int | of those, logons whose destination has proc data that day |
| `proc_n_dst_new` | int, NULL | destinations where a process new to the host (host has >= 3 days of proc history) started within 10 min after the logon. NULL when `n_logons_covered` = 0 |
| `proc_share_new` | double, NULL | share of covered logons followed by such a new process |
| `proc_max_rarity` | int 0..4, NULL | how rare the rarest such process was: +1 for each b2 spread cut-off it is under (first run on < 500, < 100, < 50, < 10 hosts in the last 24 h). 0 = no new process, or only processes already new on >= 500 hosts |
| `score_<model>` | float (0, 1] | Isolation Forest anomaly score `-score_samples`, main seed; higher = more isolated |

The model fills NULL proc features with 0, so missing proc data never raises a score. The stored columns
keep the NULLs.

## `curated/tv6/b3/if_user_day.parquet`

One row per (account, day) on days 4..58: 366,512 rows, the same user-days as TV4's `alerts_user_day`
(check b6 K2).

| Column | Meaning |
|---|---|
| `user_id`, `day` | key |
| `n_hours` | hours with remote logons that day |
| `n_logons_remote`, `n_logons_covered`, `proc_coverage` | logons that day, how many reached a host with proc data, and the share |
| `score_<model>` | maximum hourly score of that model that day (V7's unit: one alert per account per day) |
| `peak_hour`, `peak_time_seconds` | hour of the main model's maximum; `peak_time_seconds = (day-1)*86400 + peak_hour*3600 + 1`, as TV4, for the V3 -> V4 hand-off |
| `primary_src_comp`, `top_dst_comp`, `proc_*` | context and proc features of that peak hour |

## `curated/tv6/b3/if_user_hour_seeds.parquet`

The same rows as `if_user_hour` (`user_id`, `day`, `hour_of_day`), one column `score_<model>_s<seed>` per model and
seed (18 columns; `_s0` equals `score_<model>` of `if_user_hour`), for the seed sensitivity in b6. Hours, not the
daily maximum, because the catch rule reads the hours (below). 6,096,663 rows.

## `curated/tv6/b6/eval_if_curves.parquet`

TV4's curve schema (`analysis/evaluate_q6.py: budget_curves`), `run_tag = 'tv6_if'`, one row per
(`method` = model, `target_budget`): `threshold` (median X_d over days 4..30), `threshold_min`, `threshold_max`,
`alerts_per_day_eval`, `alerts_per_day_quiet`, `caught_/total_/recall_user_day`, `caught_/total_/recall_event`,
`n_early_only`, `median_latency_min`, `iqr_latency_min`. This is what `dashboard/ml_overlay.load_ml_curves()` hands
to V7's `extra_curves`.

The rule is TV4's (`analysis/alerting.py`): a budget B gives each day d a threshold X_d from the daily maxima of days
d-7..d-1 only; a red team user-day is caught when an hour at or after its first red team hour crosses X_d (one
alerted only earlier is counted in `n_early_only`); latency = alert time - first red team second, in minutes. The
alert time is the end of that hour; for the lists with the new-process features (`*_proc`) it is 10 min later, when
the process window of the hour's last logon has ended (`evaluate_ml.PROC_WINDOW_S`).
The IF's X_d has no floor (`min_score = 0`, its hour table keeps every hour); the z-score keeps TV4's floor 1.0. The
IF has no score before day 4, so it has no X_d on day 4.

Denominators are TV4's: 175 red team user-days and 724 red team rows on days 4..30. 34 of the 724 rows are
exact duplicates in the red team file (690 distinct events). TV4 counts them, and b6 keeps their count so
the lines stay comparable.

---

## `curated/tv6/b3_feedback/eval_if_feedback.parquet`

From `analysis/isolation_forest_feedback.py`. One row per (`budget`, `variant`, `method`, `seed`): V7's two Isolation
Forest lists (`if_no_ntlm`, `if_no_ntlm_proc`) read at the budget `budget` of the SOC replay's automatic team
(`dashboard/soc_replay.BUDGETS`, V3's choices). `variant`: `b3` (b3's scores) or `feedback` (the same forests fitted
without the user-hours that hold a logon that run confirmed, by the time of each fit). `seed`: 0, 1, 2. The other
columns are those of `eval_if_curves.parquet` at `target_budget` = `budget` (the same rule; `alerts_per_day_eval`,
`recall_user_day`, `recall_event`, `median_latency_min`, ...). No host or account IDs. 84 rows.

## Data dictionary – TV6 b4 (machine groups; for TV3 to merge into the shared data dictionary)

- **Owner/steward:** TV6
- **Produced by:** `analysis/machine_groups.py` + `analysis/sql/groups_01_user_host.sql`, `groups_02_host_pairs.sql`
- **Checks:** `reports/tv6/machine_groups/report.md` (8 PASS); lineage and sha256 in `reports/tv6/machine_groups/manifest.json`
- **Inputs:** TV3's `curated/edge_day` and `curated/dim_host` (`<LANL_OUT>/curated`, commit `0abb087`).
- **Meaning:** the machine groups are **inferred from behaviour**: two hosts are in the same group when the same
  accounts work on both. LANL has no host names, subnets or asset list, so this is a hint for reading the spread, not
  ground truth. Like TV3's `dim_host.role` it uses all 58 days, so it is **not used as a model feature**, and since
  19/12 V6 does not read it either: at the "now" mark it would show groups shaped by logons that have not happened
  yet. This map fixes the method and its parameters; V6 reads the maps rebuilt each day from past days only
  (`curated/tv6/b4_rolling/`, below).
- **Labels:** no table has labels. The evaluation against the red team runs only after the map is written, and is
  only in the report.

## How it is built (fixed before looking at red team results)

1. Account → the hosts it uses, as source or destination of its logons (`analysis/sql/groups_01_user_host.sql`).
2. Host pairs weighted by shared accounts: each account using k hosts adds 1/(k−1) to each pair. Server hosts
   (TV3's role) and "wide" accounts, i.e. those using more hosts than the 99th percentile (55 hosts), are left out,
   because both tie every group together (`analysis/sql/groups_02_host_pairs.sql`).
3. Louvain (NetworkX 3.6.1, seed 0). The resolution is the smallest value in {1, 2, 3, 5, 8} that meets two
   conditions: the largest group has ≤ 500 hosts (small enough to isolate at once) and seeds 0/1/2 agree (pairwise
   ARI ≥ 0.7). Result: **3**. Groups under 5 hosts count as "no group".
4. A second map from days 31–58 only (no red team in the labels), to check robustness.

## `curated/tv6/b4/host_group.parquet`: one row per host in `dim_host` (15,574)

| Column | Type | Meaning |
|---|---|---|
| `host` | varchar | Host (key) |
| `role` | varchar | `server` / `workstation` / `other`, copied from TV3's `dim_host` |
| `kind` | varchar | `group` (in a group of ≥ 5 hosts; 11,497 hosts), `server` (156), `small` (a group of 2–4 hosts; 867), `single` (shares no account with any other host; 2,714), `no_logons` (no successful human logon; 340) |
| `group_id` | varchar | `G001`…`G114`, numbered by decreasing size; NULL when `kind` is not `group` |
| `group_size` | int | Hosts in the group |
| `kind_q31_58`, `group_id_q31_58` | varchar | As above, for the map built on days 31–58 only (codes `Q…`). ARI against the main map: 0.38 |

## `curated/tv6/b4/group_summary.parquet`: one row per group (114)

| Column | Meaning |
|---|---|
| `group_id` | Key |
| `n_hosts`, `n_workstation`, `n_other` | Hosts, split by TV3's role (groups hold no servers) |
| `n_accounts` | Accounts (wide accounts left out) using at least one host in the group |

## `curated/tv6/b4/b4_summary.json`

Parameters, statistics of the map, red team destinations by `kind`, and the evaluation results. Until 19/12 V6
quoted the `evaluation_by_groups_touched` part of the days 31–58 map; it now quotes its own maps'
(`b4_rolling_summary.json`). `analysis/machine_groups_rolling.py` reads the parameters from here.

## `curated/tv6/b4_rolling/host_group_by_day.parquet`: one row per (map, day, host) (2,726,194)

From `analysis/machine_groups_rolling.py`; checks in `reports/tv6/machine_groups_rolling/report.md`, lineage and
sha256 in its `manifest.json`. For each day d (2–58), four maps built with b4's method and parameters (resolution,
seed, minimum group, the broad-account quantile, here taken over the window) from the past W days only, days
max(1, d − W) to d − 1. **V6 reads the `past 14 d, window servers` maps** (`dashboard/group_data.MAP`): at the clock
on day d, the map of day d, which an analyst has from 00:00 that day; the other three are for the comparison in the
report. Not a model feature. Group ids are per map and per day, so they cannot be compared from one day to the next
(the report matches groups by shared hosts). No labels.

| Column | Type | Meaning |
|---|---|---|
| `map` | varchar | `past 7 d, window servers`, `past 14 d, window servers`: the server list is rebuilt from the window with `dim_host`'s rule (≥ 20 accounts log on from another host), so the map uses nothing from day d on. `past 7 d, 58-day servers`, `past 14 d, 58-day servers`: `dim_host`'s server list, built from all 58 days |
| `day` | int | The day the map is for (2–58) |
| `window_first`, `window_last` | int | The days the map uses: max(1, `day` − W) and `day` − 1 |
| `host` | varchar | A host with a successful human logon in the window, or on the map's server list (with the 58-day list, all 156 servers on every day) |
| `kind` | varchar | `group`, `server`, `small`, `single`, as in `host_group.parquet`, on that map (`no_logons` has no row) |
| `group_id` | varchar | `G001`…, numbered by decreasing size on that map; NULL when `kind` is not `group` |
| `group_size` | int | Hosts in the group |

## `curated/tv6/b4_rolling/b4_rolling_summary.json`

Parameters, the checks' status and the evaluation results of every map (`evaluation`, and
`evaluation_by_groups_touched`: the same day, split by the groups the attacker had touched). V6 quotes
`evaluation_by_groups_touched` of its own maps. Counts only; written after the labels are read, once the map table
is in place.

## What V6 also reads

- `$LANL_OUT/analysis/spread/remote_logon.parquet` (the team's `analysis/spread.py`, the same tree as V5): hop 1 is
  every remote logon from the alerted host (or by the alerted account) from 24 hours before the alert; from hop 2 on,
  only new edges within 24 hours after the source host was touched; each host takes its earliest touch; cut at the
  shared clock's "now".
- `curated/tv6/logon_proc` (b2): the new-process columns of the logon that reached each host. The table has exactly
  100,879,723 human remote logons, the same as the rows of `remote_logon.parquet`.
- `curated/tv6/proc_new_flags.parquet` (b2): each host's first day with proc data. When a host is still in its 3-day
  warm-up, has no proc data that day, or the logon that reached it has not yet had its full 10 minutes at the "now"
  mark, the "new process" column is *unknown*, not *no*.
