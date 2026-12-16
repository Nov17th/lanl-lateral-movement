# Feature specification (TV4)

Feature definitions for anomaly scoring (Q2, Q3), alert triage (V3), threshold evaluation (Q6, V7), and downstream Isolation Forest modelling (TV6). Every feature group is traced back to the data checks in [`reports/data_check/`](../reports/data_check/) and terms in [`docs/glossary.md`](glossary.md).

## 1. Evidence from data checks (D6 and follow-ups)

| Finding | Measured value | Design decision |
|---|---|---|
| **D6 new-edge lift** | Red team 29.6% vs normal 0.07% (**426.7x** lift after 3-day warm-up) | Include first-seen edge counts (`n_new_user_dst`, `n_new_src_dst`, `n_new_user_src`) as core signals |
| **P1 / M3 reused pairs** | 129/440 red team `(user, host)` pairs existed before red team use; ordinary activity still produces median 649 new remote edges/day (1,094/day on days 4–30) | New edges alone are insufficient: combine with hourly burst counts (`n_logon_success`, `n_dst_hosts`) and target rarity; evaluate recall per `user-day` and per event, not only new edges |
| **M2 target-host rarity** | Target-host rarity ranks red team new edges at median **6.0%** (78.2% in top 10%), far stronger than ALS (23.3%) | Compute causal target-host rarity (`max_dst_rarity`, `sum_new_dst_rarity`) using only history strictly before day `d` |
| **D7 NTLM bias** | Red team 100% NTLM vs 3% normal (all human auth events); floor rule `new edge + NTLM` gives 158 alerts/day (median per edge, `m3.json`; 159.04 user-days/day in the Q6 unit) | **Never pre-filter on NTLM.** Tag NTLM features under ablation group `ntlm` so Q6/V7 always report both `full` and `no_ntlm` |
| **D7 4 source hosts** | `C17693` accounts for 701/749 labelled events | **Never use host IDs as features.** Tag behavioural source-host feature (`max_src_distinct_users`) under ablation group `srchost` |
| **F1 `?` by event type** | `?` in `auth_type`/`logon_type` is 100% N/A outside `LogOn`, and only 0.0194% (~90k rows) truly missing inside `LogOn`; 12 truncated variants of `MICROSOFT_AUTHENTICATION_PACKAGE_V1_0` exist | Compute auth/logon-type features strictly on `auth_orient = 'LogOn'` and normalize `auth_type LIKE 'MICROSOFT_AUTHENTICA%'` |
| **D5 human accounts** | 67.5% of auth rows are machine (`$`) or system accounts; 27/749 red team events use local human accounts `U<N>@C<N>` | Filter with `NOT NOISE_USER_SQL` (same rule as `checks/lanl_check.py`); **never restrict to `@DOM1` only** |
| **D4 / Round 9 timing** | 24h ACF = 0.70, 7d ACF = 0.71; busiest relative hours are 8–14; `C17693` ran mainly during working hours (6.6–23.1h) | Use a 7-day rolling baseline; keep `is_off_hours` (outside 8–17) tagged under ablation group `offhours` to verify its limited impact in Q6 |
| **C6 user-hour table size** | 6,470,013 human `LogOn` user-hour rows in TV1's C6 count, which includes local logons. The built `features_user_hour` keeps remote logons only (`src_comp <> dst_comp`): **6,384,239** rows, all 282 red team user-hours present (0.0044%) | Aggregate at `(user_id, day, hour_of_day)` and `(dst_comp, day, hour_of_day)` in pure ANSI SQL (DuckDB + Spark SQL compatible) |

## 2. Hygiene and anti-leakage rules

1. **Event scope:** `auth_orient = 'LogOn'`, remote logons (`src_comp <> dst_comp`), human accounts (`NOT NOISE_USER_SQL` from `checks/lanl_check.py`, keeping both `U<N>@DOM*` and `U<N>@C*`).
2. **Time mapping:** `day = FLOOR((time - 1) / 86400) + 1` (`1..58`), `hour_of_day = FLOOR(((time - 1) % 86400) / 3600)` (`0..23`), `hour_bin = FLOOR((time - 1) / 3600)` (`0..1391`).
3. **Causal rarity (no future leakage):** `prev_users_on_dst` (and `prev_users_on_host`) counts distinct users that logged on to that host on days strictly `< day` (`day - 1` and earlier). Never use 58-day global counts.
4. **Causal baselines:** Anomaly scoring (TV4 b3) compares each entity only against its own rolling 7-day past window `[d - 7, d - 1]`. Days 1–3 are marked `is_eval_day = False` (warm-up; 25/749 = 3.3% red team events fall in days 2–3).
5. **SQL portability:** Feature SQL is written in standard ANSI SQL without DuckDB-only syntax (`QUALIFY`, `ARG_MAX`, `FILTER (WHERE ...)`, `LIST()`) so TV2 can re-run it on Spark SQL for V9.

## 3. Table 1: `features_user_hour`

Primary key: `(user_id, day, hour_of_day)` (with monotonic `hour_bin`). Consumed by TV4 b3 (Q2/Q6 scoring) and TV6 b3 (Isolation Forest).

| Column | Type | Group | Ablation tag | Formula / definition |
|---|---|---|---|---|
| `user_id` | `VARCHAR` | key | — | Human account (`src_user`, e.g. `U1653@DOM1`, `U12@C3388`) |
| `day` | `INTEGER` | key | — | Relative day `1..58` |
| `hour_of_day` | `INTEGER` | key | — | Relative hour `0..23` |
| `hour_bin` | `INTEGER` | key | — | Continuous hour index `0..1391` |
| `n_logon_success` | `INTEGER` | burst | `base` | Successful remote `LogOn` count in the hour |
| `n_dst_hosts` | `INTEGER` | burst | `base` | Distinct `dst_comp` reached in the hour |
| `n_new_user_dst` | `INTEGER` | new_edge | `base` | Distinct `(user_id, dst_comp)` first seen in this `hour_bin` |
| `n_new_src_dst` | `INTEGER` | new_edge | `base` | Distinct `(src_comp, dst_comp)` first seen in this `hour_bin` |
| `n_new_user_src` | `INTEGER` | new_edge | `base` | Distinct `(user_id, src_comp)` first seen in this `hour_bin` |
| `max_dst_rarity` | `DOUBLE` | rarity | `base` | `MAX(1.0 / (1.0 + prev_users_on_dst))` across targets in the hour |
| `sum_new_dst_rarity` | `DOUBLE` | rarity | `base` | `SUM(1.0 / (1.0 + prev_users_on_dst))` over new `(user_id, dst_comp)` edges in the hour |
| `n_logon_fail` | `INTEGER` | failure | `base` | Failed remote `LogOn` count in the hour |
| `fail_ratio` | `DOUBLE` | failure | `base` | `n_logon_fail / (n_logon_success + n_logon_fail)` |
| `network_logon_ratio` | `DOUBLE` | auth_type | `base` | Share of successful `LogOn` rows with `logon_type = 'Network'` |
| `ntlm_ratio` | `DOUBLE` | auth_type | `ntlm` | Share of successful `LogOn` rows with `auth_type = 'NTLM'` |
| `n_ntlm_new_edges` | `INTEGER` | auth_type | `ntlm` | Distinct new `(user_id, dst_comp)` edges authenticated via `NTLM` |
| `is_off_hours` | `TINYINT` | timing | `offhours` | `1` if `hour_of_day < 8 OR hour_of_day >= 18`, else `0` |
| `max_src_distinct_users` | `INTEGER` | source_host | `srchost` | Max distinct human users seen logging out of the user's `src_comp` so far today, up to and including this hour (never later hours) |
| `primary_src_comp` | `VARCHAR` | context | — | Dominant `src_comp` in the hour (for V3, TV3 Q5 join, and explanations; never scored) |
| `top_dst_comp` | `VARCHAR` | context | — | Rarest / new `dst_comp` in the hour (for V3 explanations and TV6 `proc` join; never scored) |

## 4. Table 2: `features_host_hour`

Primary key: `(dst_comp, day, hour_of_day)` (with `hour_bin`). Consumed by TV4 b3 for **Q3** (*"Which hosts suddenly receive logons from unfamiliar accounts?"*).

| Column | Type | Group | Ablation tag | Formula / definition |
|---|---|---|---|---|
| `dst_comp` | `VARCHAR` | key | — | Target host receiving remote human `LogOn` |
| `day` | `INTEGER` | key | — | Relative day `1..58` |
| `hour_of_day` | `INTEGER` | key | — | Relative hour `0..23` |
| `hour_bin` | `INTEGER` | key | — | Continuous hour index `0..1391` |
| `n_new_users_to_host` | `INTEGER` | unfamiliar_user | `base` | Distinct users logging on to `dst_comp` for the first time in this `hour_bin` |
| `new_user_ratio` | `DOUBLE` | unfamiliar_user | `base` | `n_new_users_to_host / n_distinct_users_to_host` |
| `n_distinct_users_to_host` | `INTEGER` | host_volume | `base` | Total distinct human users logging on to `dst_comp` in the hour |
| `n_distinct_src_comps` | `INTEGER` | host_volume | `base` | Total distinct source hosts connecting to `dst_comp` in the hour |
| `prev_users_on_host` | `INTEGER` | host_rarity | `base` | Cumulative distinct users on `dst_comp` on days `< day` |
| `host_ntlm_ratio` | `DOUBLE` | auth_type | `ntlm` | Share of successful `LogOn` rows into `dst_comp` using `NTLM` |
| `sample_new_user` | `VARCHAR` | context | — | Representative new user for V3 Q3 reason text (never scored) |

## 5. Ablation configurations for Q6

| Config name | Included ablation tags | Purpose in Q6 / V7 |
|---|---|---|
| `full` | `base`, `ntlm`, `offhours`, `srchost` | Primary statistical score |
| `no_ntlm` | `base`, `offhours`, `srchost` | Mandatory NTLM bias control (D7) |
| `no_offhours` | `base`, `ntlm`, `srchost` | Measures off-hours contribution (Round 9) |
| `no_srchost` | `base`, `ntlm`, `offhours` | Controls for 4-source-host concentration (D7) |

## 6. Schema contract with teammates

- **From TV3 (`pipeline/`, clean & curated):** TV4 reads through a single SQL source view (`v_auth_human_remote`). As long as TV3 preserves `time, day, src_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome` (and keeps `U<N>@C<N>`), switching from raw to clean/curated is a one-line path change.
- **To TV6 (`features_user_hour.parquet`):** Exported to `$LANL_OUT/tv4/features_user_hour.parquet` with exact column names above so TV6 b3 can join `proc` new-process features on `(top_dst_comp, day, hour_of_day)` and run Isolation Forest on `analysis.feature_spec.get_feature_names("user_hour", ablation="no_ntlm")` or `"full"`.
- **Programmatic registry:** Maintained in [`analysis/feature_spec.py`](../analysis/feature_spec.py).

## 7. Scoring, threshold and evaluation (b3, b6, V3, V7)

**Score (b3, `analysis/score_anomalies.py`).** Each hour is scored only against the past:

- robust z-scores against the entity's own `[d-7, d-1]`;
- `S_peer`, the share of all entity-hours of `[d-7, d-1]` with a lower rarity signal. The same day is never used: ranking within the day needs hours that have not happened yet.

**Threshold (`analysis/alerting.py`).** The analyst fixes a budget B (alerts per day) in advance. On day d the threshold `X_d` is the `(B·n)`-th highest daily-max score over the `n` reference days `[d-7, d-1]`, never below `MIN_SCORE = 1.0`. Two details:

- Warm-up days 1–3 are left out of the reference because they have little or no history and their scores are inflated. Day 4 uses day 3.
- `X_d` is fixed at 00:00 of day d.

An entity raises an alert at the end of its first hour with score ≥ `X_d`. V3 shows that hour's score and reason once the dashboard clock reaches it, and hands V4/V5 the first second of that hour. The realized alerts per day vary around B: weekdays get more and weekends fewer, because a 7-day reference mixes both. V7 plots the realized rate on its x-axis.

**Evaluation (b6, `analysis/evaluate_q6.py`).**

- A red team user-day (or host-day) is caught only if an hour at or after its first red team event crosses `X_d`.
- An entity-day alerted only in earlier hours is counted apart as `n_early_only` and is not caught.
- Latency is in minutes, from the first red team second to the end of the alert hour, so the minimum is the rest of that hour.
- Event recall sums the red team events of the caught user-days.

**Where the parameters come from.**

| Parameter | Value | Source |
|---|---|---|
| Baseline window | 7 days | Covers one weekly cycle; reasoning, not labels |
| `SIGMA_MIN`, `Z_CAP` | 0.35, 10 | Stops z from blowing up when MAD = 0 (95% of hours have no new edge); reasoning |
| Warm-up | days 1–3 | No history yet; reasoning, then checked against the score distribution |
| `MIN_SCORE` | 1.0 | Below it an hour shows nothing beyond the peer floor; reasoning |
| Feature weights (b3) | see code | **Hand-tuned while looking at days 4–30 recall** (labels). There is no held-out set, so the recall on days 4–30 is optimistic. Days 31–58 only measure false alarms. |
| `cold_start_account` weight | 0.5 | From the manual review labels (a) (docs/review_checklist.md), not from red team labels |

**Known limits.**

- Hours with only failed logons and no success are dropped by the fail LEFT JOIN, so `fail_ratio` never sees them.
- The baseline counts active hours only: an account idle for 7 days has no baseline. This is the `cold_start_account` review rule.
- The review checklist counts "No data" as No. `review_evidence.py` prints how many (a) labels would turn (c) otherwise.
