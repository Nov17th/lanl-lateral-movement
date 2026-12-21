# Data dictionary

What every column and every table in this project means. Part 1 describes the columns, Part 2 describes the tables
(layer, size, coverage, owner). For security terms see [glossary.md](glossary.md).

Source: LANL "Comprehensive, Multi-Source Cyber-Security Events" (58 days, 1,648,275,307 events in 5 files,
CC0). All five files share one anonymized ID space, so they can be joined: users `U123@DOM1`, hosts `C123`,
processes `P123`, ports `N123`.

All numbers below were computed from the converted Parquet data (raw), from the clean layer built by
`pipeline/run_clean_auth.py` and from the curated layer built by `pipeline/run_curated.py`. Data paths are written as `<LANL_OUT>/...`, the folder set by `--out` or `LANL_OUT`.

## Conventions

- **Time:** `time` is in seconds counted from 1; the real dates are not disclosed.
- **Day:** `day = (time - 1) // 86400 + 1`, so 1..58 (checked on every row of every source).
  In the raw layer `day` comes from the folder name (`day=N`), so read with `hive_partitioning=true`.
  In the clean layer `day` is also stored inside the files.
- **Anonymization:** the same ID means the same user, host or process in every file.
  User names look like `name@DOMAIN`. The domain part is usually `DOM1`, other domains exist (`DOM3`, `DOM5`, `DOM9`...),
  and it can be a host ID (a local account on that host, for example `SYSTEM@C586`).
- **Nulls:** none in raw and clean. Missing values are written as the text `?` (see below). The only NULLs in the
  project are the flow columns of `host_day` on days without flows (see the curated tables).
- **`?` is not always "missing":** in `auth_type` and `logon_type` it means "not applicable" for every event type except
  `LogOn`. Only on `LogOn` rows is it truly missing (90,616 rows, 0.019% of raw LogOn rows). The clean layer writes
  `N/A` for the first case and keeps `?` for the second (3 rows left).

---

# Part 1: Columns

## auth: one authentication event (the backbone, 10 columns)

| Column | Type | Meaning | Values / example |
|---|---|---|---|
| `time` | BIGINT | Seconds since the start of the data | `5181` |
| `src_user` | VARCHAR | Account that starts the authentication | `U220@DOM1`, `C2652$@DOM1` (machine account), `SYSTEM@C586`, `?` |
| `dst_user` | VARCHAR | Account that is authenticated at the destination | Same format as `src_user`. Differs from `src_user` on `AuthMap` rows |
| `src_comp` | VARCHAR | Host the event comes from | `C1216` |
| `dst_comp` | VARCHAR | Host the event goes to. `src_comp != dst_comp` is a remote logon | `C528`. On `TGS` rows it can be `TGT` or a user ID |
| `auth_type` | VARCHAR | Authentication package | See table below |
| `logon_type` | VARCHAR | Windows logon type | See table below |
| `auth_orient` | VARCHAR | Event kind | See table below |
| `outcome` | VARCHAR | Result | `Success` (98.8%), `Fail` (1.2%). Failures are recorded only for users with at least one success |
| `day` | BIGINT | Day 1..58 | `1` |

**`auth_orient`** (raw → clean row counts):

| Value | Meaning | Raw | Clean |
|---|---|---|---|
| `LogOn` | A logon. The only kind that should be used to build host and edge tables | 468,170,253 | 124,409,154 |
| `LogOff` | A logoff | 436,100,783 | 139,451,528 |
| `TGS` | Request for a Kerberos service ticket | 99,003,278 | 44,957,134 |
| `TGT` | Kerberos ticket-granting ticket issued at logon | 38,390,589 | 15,144,179 |
| `AuthMap` | Mapping of one account to another. `dst_user` is often a machine account | 9,571,401 | 7,704,752 |
| `ScreenLock` / `ScreenUnlock` | Screen lock and unlock | 99,556 / 94,599 | 99,556 / 94,599 |

**`auth_type`:**

| Value | Meaning | Raw | Clean |
|---|---|---|---|
| `?` | Not applicable outside `LogOn`; missing on `LogOn` | 583,350,819 | 1 |
| `N/A` | Not applicable (clean layer only; replaces `?` outside `LogOn`) | - | 207,451,748 |
| `Kerberos` | Default domain protocol | 362,830,725 | 110,782,426 |
| `Negotiate` | Uses Kerberos, falls back to NTLM | 55,047,638 | 2,470,519 |
| `NTLM` | Older challenge-response protocol (hash based) | 49,341,300 | 11,134,505 |
| `MICROSOFT_AUTHENTICATION_PACKAGE_V1_0` | Same family as NTLM (MSV1_0), kept separate so NTLM figures stay comparable. Raw data also holds more than ten truncated spellings of this name; the clean layer merges them into this value | 746,676 | 21,703 |
| Rare packages | `NETWARE_AUTHENTICATION_PACKAGE_V1_0`, `Wave`, `Setuid`, `ACRONIS_RELOGON_AUTHENTICATION_PACKAGE`, `CygwinLsa`, `TivoliAP` | 1 to 911 each | dropped by the human filter |
| `N` | One value cut to a single character (1 `LogOn` row, day 15); its type cannot be recovered | 1 | becomes `?` |

**`logon_type`:** `Network` (from another host, 845,706,092 raw rows), `Service`, `Unlock`, `Interactive`
(at the keyboard), `Batch` (scheduled task), `NewCredentials`, `NetworkCleartext`, `RemoteInteractive` (RDP),
`CachedInteractive`, `?` (147,250,039 raw rows), `N/A` (clean layer only, 68,000,220 rows). `Service` and `Batch` are
usually not people.

For the exact text-to-Windows-ID reference and contextual `?`/`N/A` handling,
see [TV2's logon-type lookup](reference-lookups.md#logon-type).

## flows: one network flow (5 columns of traffic plus keys, 10 columns)

| Column | Type | Meaning | Values / example |
|---|---|---|---|
| `time` | BIGINT | Start of the flow, seconds | `1` |
| `duration` | BIGINT | Length of the flow in seconds | 0..76 |
| `src_comp` | VARCHAR | Source host | `C1065` |
| `src_port` | VARCHAR | Source port. A number is a real port; `N<k>` is an anonymized port | `389`, `N1136` (71% are `N<k>`) |
| `dst_comp` | VARCHAR | Destination host | `C3799` |
| `dst_port` | VARCHAR | Destination port, same format as `src_port` | `445` (25.9M flows), `80`, `389`, `137`, `139`, `88`. 64% are `N<k>` |
| `protocol` | INTEGER | IP protocol number | `6` TCP (116.6M), `17` UDP (10.1M), `1` ICMP (3.3M), `41` (506) |
| `packets` | BIGINT | Packets in the flow | 1..2,471,188 |
| `bytes` | BIGINT | Bytes in the flow | 46..2,681,847,376 |
| `day` | BIGINT | Day | `1` |

Ports are text because of the `N<k>` values. SMB is port 445 and 139, RPC is port 135, LDAP is 389.

For protocol-aware candidate service names, use [TV2's port reference](reference-lookups.md#port-lookup).
Keep anonymized tokens unchanged; a registered port name does not establish
the actual application. The storage locations, owners and lineage are indexed
in the [data catalog](data_catalog.md).

## dns: one name lookup (4 columns)

| Column | Type | Meaning | Values / example |
|---|---|---|---|
| `time` | BIGINT | Seconds | `2` |
| `src_comp` | VARCHAR | Host that asks (15,013 distinct) | `C4653` |
| `resolved_comp` | VARCHAR | Host whose name was looked up (13,776 distinct) | `C5030` |
| `day` | BIGINT | Day | `1` |

## proc: one process start or end (6 columns)

| Column | Type | Meaning | Values / example |
|---|---|---|---|
| `time` | BIGINT | Seconds | `7922` |
| `user` | VARCHAR | Account that runs the process. 83% are machine accounts (`C...$@DOM1`) | `C1256$@DOM1` |
| `comp` | VARCHAR | Host (11,960 distinct) | `C1256` |
| `proc` | VARCHAR | Anonymized process name (62,974 distinct) | `P14` |
| `start_end` | VARCHAR | `Start` (335,842,571) or `End` (90,202,525) | `Start` |
| `day` | BIGINT | Day | `1` |

## redteam: one attack step, the ground truth (5 columns)

| Column | Type | Meaning | Values / example |
|---|---|---|---|
| `time` | BIGINT | Seconds | `830548` |
| `user` | VARCHAR | Account used by the red team (104 distinct) | `U1653@DOM1` |
| `src_comp` | VARCHAR | Source host. Only 4 distinct; `C17693` has 701 of the 749 events | `C22409` |
| `dst_comp` | VARCHAR | Destination host (301 distinct) | `C754` |
| `day` | BIGINT | Day (2..30, 18 distinct days) | `10` |

Do not use `src_comp` as a model feature (the model would just memorize 4 hosts).

## Curated layer: six tables built from the clean layer and the flows

Built from `LogOn` events of the clean `auth` (successful logons of human accounts) and from raw `flows`. "Remote"
means source host <> destination host. The red team log is not part of any curated table, so a feature table cannot
learn the answer from it; join `redteam` only when evaluating.

### edge: one (user, source host, destination host) over the whole period (435,282 rows)

| Column | Type | Meaning |
|---|---|---|
| `src_user` | VARCHAR | User who logged on (same ID as `redteam.user`) |
| `src_comp` | VARCHAR | Host the logon started from |
| `dst_comp` | VARCHAR | Host logged on to |
| `is_local` | BOOLEAN | `src_comp = dst_comp` (47,998 edges, 23.5M logons); keep them out of lateral-movement counts |
| `first_time` | BIGINT | Second of the first logon on this (user, source, destination) path. A "new edge" in this project is the first remote logon of a user to a host: take `min(first_time)` per (`src_user`, `dst_comp`) over rows with `NOT is_local` |
| `first_day` | BIGINT | Day of `first_time` |
| `last_day` | BIGINT | Day of the last logon |
| `n_days` | BIGINT | Number of days with at least one logon on this edge |
| `n_logon` | BIGINT | Number of logons (sums to 124,409,154 = all `LogOn` rows of the clean layer) |
| `n_ntlm` | BIGINT | Of those, logons with `auth_type = NTLM` (70,220 edges have at least one); use it to report results with and without NTLM |

**New edge: group first.** Counting the rows of `edge` gives about 9 times more new edges, because one row is a single
source host. Grouped per (`src_user`, `dst_comp`) without local logons
(`SELECT src_user, dst_comp, min(first_time) AS first_time FROM edge WHERE NOT is_local GROUP BY ALL`), the median is
about 650 new edges per day from day 4 and about 1,100 on days 4..30, the plan's figures.

**User = `src_user`.** On 1,110,301 clean `LogOn` rows `dst_user` differs from `src_user`; only 3,152 of them are remote
logons, and every red team step has `src_user = dst_user`.

`edge_day` is the same table per day (3,779,984 rows): it has `day` and `last_time` (the first and last logon of that
day) instead of `first_day`, `last_day` and `n_days`. For "new edges per day", group by (`src_user`, `dst_comp`)
first, as above.

### host_day: one host on one day (482,894 rows)

| Column | Type | Meaning |
|---|---|---|
| `day`, `host` | BIGINT, VARCHAR | Key |
| `n_logon_out`, `n_dst_hosts`, `n_users_out` | BIGINT, BIGINT | Remote logons that start on the host that day, distinct hosts reached, distinct users |
| `n_logon_in`, `n_src_hosts_in`, `n_users_in` | BIGINT, BIGINT | Remote logons that arrive on the host that day, distinct source hosts, distinct users |
| `n_flows_out` | BIGINT | Flows that start on the host that day |
| `fanout_smb_rpc` | BIGINT | **SMB/RPC fan-out:** distinct destination hosts reached on port 135, 139 or 445 that day (same definition as `checks/lanl_probe.py` and the glossary) |
| `flow_coverage` | VARCHAR | How complete the flows of that day are (see `flow_coverage`) |

Auth columns are always measured (auth has 58 days; 0 means no remote logon). The two flow columns are **NULL when
`flow_coverage = 'none'`** (no flows that day), so "not measured" is never confused with 0. On `partial` and `sparse`
days a 0 only means none were seen in the thin log; Q5 uses days 1..23 (`full` and `partial`).

### host_day_rank: rank of the SMB/RPC fan-out of one host on one day, days 1..23 (Q5, 200,696 rows)

| Column | Type | Meaning |
|---|---|---|
| `day`, `host` | INTEGER, VARCHAR | Key |
| `flow_coverage` | VARCHAR | `full` (days 1..15) or `partial` (days 16..23); other days are not ranked |
| `n_flows_out`, `fanout_smb_rpc` | BIGINT | As in `host_day`; never NULL here |
| `rank_all` | DOUBLE | `percent_rank` of `fanout_smb_rpc` among all hosts of the day (hosts without flows count as 0). Same as `src_fanout_rank_pct` in TV4's `alerts_user_day`; TV4's `alerts_user_hour` has the same rank cut at the end of each hour (equal at hour 23) |
| `rank_active` | DOUBLE | The same among hosts with `n_flows_out > 0`; NULL for the other hosts |

Explained in [q5_fanout.md](q5_fanout.md). It names hosts, so it stays in `<LANL_OUT>`; `reports/q5/group_summary.csv` holds counts only.

### flow_coverage: how complete the flows are, one row per day (58 rows)

| Column | Type | Meaning |
|---|---|---|
| `day` | BIGINT | 1..58 |
| `flow_rows` | BIGINT | Rows of raw `flows` that day (0 if the day has no flows) |
| `ratio_to_full_day` | DOUBLE | `flow_rows` / median rows of days 1..15 |
| `flow_coverage` | VARCHAR | `full` (ratio >= 0.5; days 1..15), `partial` (0.05..0.5; days 16..23), `sparse` (< 0.05; days 24, 27..30, 37), `none` (no flows; the other 29 days) |

### dim_user: one user (11,442 rows)

| Column | Type | Meaning |
|---|---|---|
| `src_user` | VARCHAR | User ID |
| `domain` | VARCHAR | Part after `@` (10,444 users in `DOM1`, 76 in `DOM9`, 28 in `DOM3`, 18 in `DOM5`, ...) |
| `first_day`, `last_day`, `n_active_days` | BIGINT | First and last day with a logon, number of days with a logon (median 37) |
| `n_logon`, `n_logon_remote` | BIGINT | All logons, and those to another host |
| `n_src_hosts` | BIGINT | Distinct hosts the user logged on from |
| `n_dst_hosts` | BIGINT | Distinct other hosts the user logged on to (median 13, max 196) |
| `n_ntlm` | BIGINT | Logons with NTLM |

11,442 users, not 12,425: the other users have no successful `LogOn` as a human account.

### dim_host: one host (15,574 rows)

| Column | Type | Meaning |
|---|---|---|
| `host` | VARCHAR | Host ID |
| `first_day`, `last_day`, `n_active_days` | BIGINT | Days the host appears in `LogOn` events or flows |
| `n_logon_in`, `n_users_in`, `n_src_hosts_in` | BIGINT, BIGINT | Remote logons to the host, distinct users, distinct source hosts (whole period) |
| `n_logon_out`, `n_users_out`, `n_dst_hosts` | BIGINT, BIGINT | Remote logons from the host, distinct users, distinct hosts reached |
| `n_logon_local` | BIGINT | Logons from the host to itself |
| `in_auth`, `in_flows` | BOOLEAN | Seen in `LogOn` events, seen as a flow source |
| `role` | VARCHAR | Guessed from behaviour, see below |

Role rule (a heuristic, LANL has no host names): `server` = at least 20 different users logged on to it from another
host (156 hosts, about the top 1%; the busiest are used by 9,000+ users); `workstation` = not a server and users start
remote logons from it (14,888 hosts); `other` = the rest (530 hosts: only local logons, few incoming logons, or seen in
flows only). The role uses all 58 days; treat it as a hint for reading alerts, not as a fact or a day-by-day feature.

---

# Part 2: Table metadata

## Tables

| Table | Layer | Path (under `<LANL_OUT>`) | Rows | Days | Owner | Built by |
|---|---|---|---|---|---|---|
| `auth` | raw | `auth/day=N/` | 1,051,430,459 | 58 (1..58) | TV1 | `checks/lanl_check.py convert` |
| `flows` | raw | `flows/day=N/` | 129,977,412 | 29 (1..24, 27..30, 37) | TV1 | same |
| `dns` | raw | `dns/day=N/` | 40,821,591 | 56 (1..24, 27..58) | TV1 | same |
| `proc` | raw | `proc/day=N/` | 426,045,096 | 58 (1..58) | TV1 | `checks/lanl_check.py convert --only proc` |
| `redteam` | raw | `redteam/day=N/` | 749 | 18 (2..30) | TV1 | `checks/lanl_check.py convert` |
| `auth` | clean | `clean/auth/day=N/` | 331,860,902 | 58 (1..58) | TV3 | `pipeline/run_clean_auth.py` |
| `flow_coverage` | curated | `curated/flow_coverage.parquet` | 58 | 58 | TV3 | `pipeline/run_curated.py` |
| `edge_day` | curated | `curated/edge_day/day=N/` | 3,779,984 | 58 | TV3 | same |
| `host_day` | curated | `curated/host_day/day=N/` | 482,894 | 58 | TV3 | same |
| `edge` | curated | `curated/edge.parquet` | 435,282 | all | TV3 | same |
| `dim_user` | curated | `curated/dim_user.parquet` | 11,442 | all | TV3 | same |
| `dim_host` | curated | `curated/dim_host.parquet` | 15,574 | all | TV3 | same |
| `host_day_rank` | Q5 | `q5/host_day_rank.parquet` | 200,696 | 23 (1..23) | TV3 | `pipeline/run_q5.py` |

- Raw is read-only.
- `flows`, `dns`, `proc` and `redteam` have no separate clean copy: they contain no `?` and no NULL, so clean equals raw.
  Read them from the raw folders.
- Storage: the shared TV2 HDFS store is available on its storage laptop (checked 2026-12-10).
  Prefix raw paths with `/lanl/raw/`; clean auth is `/lanl/clean/auth/day=N/`.
  Clean flows/dns/proc/redteam use their raw HDFS paths, without a separate copy.
  Curated stays as local Parquet for analysis/dashboard use. HDFS URIs inside Docker
  start with `hdfs://namenode:9000`; see [the shared-store workflow](hdfs.md#shared-store-workflow).
- Per-day row counts: `reports/clean/auth_clean_by_day.csv` (auth), `reports/curated/curated_by_day.csv` (curated), `reports/data_check/coverage_by_day.csv` (auth, flows, dns),
  `reports/data_check/proc_coverage_by_day.csv` (proc).

## Clean layer for `auth`

Same 10 columns as raw. Four steps, one SQL file each in `pipeline/clean/`, each step counted per day:

| Step | File | Rule | Rows after (58 days) |
|---|---|---|---|
| 0 | - | Raw | 1,051,430,459 |
| 1 | `auth_01_filter_human.sql` | Keep `Success` only; drop machine accounts (`...$`), SYSTEM, LOCAL SERVICE, NETWORK SERVICE, ANONYMOUS LOGON and user `?` in `src_user` (same as `HUMAN_OK`). Failed events of human accounts (9,831,543, of which 1,476,135 `LogOn`) stay in raw only (see below) | 331,860,902 |
| 2 | `auth_02_na_by_event.sql` | `?` in `auth_type` / `logon_type` becomes `N/A` unless the event is `LogOn` | 331,860,902 (values change, rows do not) |
| 3 | `auth_03_merge_auth_type.sql` | Merge truncated `MICROSOFT_AUTHENTICATION_PACKAGE_V1_0` spellings; a one-character `auth_type` becomes `?` | 331,860,902 (values change, rows do not) |
| 4 | `auth_04_dedupe.sql` | Drop rows identical in every column (none found) | 331,860,902 |

Result: 68.4% of raw rows removed (all in step 1), 0 duplicates, 0 failures, 0 machine or system accounts in `src_user`,
3 `LogOn` rows with `?` (1 in `auth_type`, 2 in `logon_type`). `dst_user` can still be a machine account.
Check it with `python pipeline/check_clean.py --out <LANL_OUT>`: it recomputes the clean layer from raw auth and also
checks `?`, NULL, `time`/`day` and duplicates in `flows`, `dns`, `proc` and `redteam`.
Failed logons stay in raw only. Read them from raw `auth` with `outcome = 'Fail' AND NOT NOISE_USER_SQL`
(`checks/lanl_check.py`); for a failure rate, divide by the rows that pass `NOT NOISE_USER_SQL` (both outcomes).
Do not use `HUMAN_OK` here: it keeps `Success` only.

## Curated layer

Six SQL files in `pipeline/curated/` (steps 0 and 3-5 run once over all days, steps 1-2 once per day). Check it with
`python pipeline/check_curated.py --out <LANL_OUT>`: 25 checks recomputed from clean auth and raw flows, all pass.

| Step | File | Output |
|---|---|---|
| 0 | `00_flow_coverage.sql` | `flow_coverage`: label every day `full` / `partial` / `sparse` / `none` against the median of days 1..15 |
| 1 | `01_edge_day.sql` | `edge_day`: `LogOn` events of the clean layer grouped by (day, user, source, destination); sums to 124,409,154 logons |
| 2 | `02_host_day.sql` | `host_day`: remote-logon counts from `edge_day` plus `n_flows_out` and `fanout_smb_rpc` from flows |
| 3 | `03_edge.sql` | `edge`: `edge_day` grouped over all days, with `first_time` |
| 4 | `04_dim_user.sql` | `dim_user` |
| 5 | `05_dim_host.sql` | `dim_host` with the role rule |

Checked: keys are unique, totals equal the clean layer, `fanout_smb_rpc` and `n_flows_out` equal a recount from raw flows
for every host and day (0 mismatches), no NULL except the flow columns of `host_day` on days without flows.
Of the 749 red team steps, 735 find their edge in `edge` (the same 735 as in raw `auth` and in the clean layer); for
all 735 of them the edge has NTLM logons. The other 14, all from C17693, are in raw `auth` at the same second, account
and source host, NTLM and successful, but to another destination host (`reports/q4/label_match.csv`).

## Known traps

- **Use `LogOn` only** for host, edge and fan-out tables. Counts in the clean layer: `TGS` rows can have `dst_comp` =
  `TGT` or a user ID (4,639,357 rows), and `AuthMap` rows can have a machine or built-in account as `dst_user`
  (3,285,366 rows: 3,135,371 machine accounts, 149,995 SYSTEM, NETWORK SERVICE or LOCAL SERVICE). `LogOn` rows have neither problem (57 machine `dst_user` rows, no non-host `dst_comp`).
- **Coverage differs by source.** `auth` and `proc` are complete. `flows` is complete on days 1..15, partial on 16..23
  (about 1/6) and almost absent after that; `dns` is sparse on days 1..26. Questions that need flows (Q1, Q5)
  use days 1..23 only.
- **Flows cannot confirm single logons:** only 6% of normal logons have a matching flow, and 1% of red team steps.
- **NTLM bias:** all 735 red team steps found in `auth` are NTLM, against 3% of normal events. Report results with
  and without NTLM.
- **`redteam` has 34 identical rows.** They are kept on purpose: the file is the ground truth (749 events).
- **`proc` is not filtered:** 83% of its rows belong to machine accounts. Whether to drop them is TV6's decision.
- **Counts of users and hosts differ by file.** The whole dataset has 12,425 users and 17,684 hosts; each file contains
  only the IDs that appear in it.
