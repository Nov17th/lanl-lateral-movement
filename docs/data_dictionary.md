# Data dictionary

What every column and every table in this project means. Part 1 describes the columns, Part 2 describes the tables
(layer, size, coverage, owner). For security terms see [glossary.md](glossary.md).

Source: LANL "Comprehensive, Multi-Source Cyber-Security Events" (58 days, 1,648,275,307 events in 5 files,
CC0). All five files share one anonymized ID space, so they can be joined: users `U123@DOM1`, hosts `C123`,
processes `P123`, ports `N123`.

All numbers below were computed from the converted Parquet data (raw) and from the clean layer built by
`pipeline/run_clean_auth.py`. Data paths are written as `<LANL_OUT>/...`, the folder set by `--out` or `LANL_OUT`.

## Conventions

- **Time:** `time` is in seconds counted from 1; the real dates are not disclosed.
- **Day:** `day = (time - 1) // 86400 + 1`, so 1..58 (checked on every row of every source).
  In the raw layer `day` comes from the folder name (`day=N`), so read with `hive_partitioning=true`.
  In the clean layer `day` is also stored inside the files.
- **Anonymization:** the same ID means the same user, host or process in every file.
  User names look like `name@DOMAIN`. The domain part is usually `DOM1`, other domains exist (`DOM3`, `DOM5`, `DOM9`...),
  and it can be a host ID (a local account on that host, for example `SYSTEM@C586`).
- **Nulls:** none. Missing values are written as the text `?` (see below). No column has a NULL in any source.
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
| Rare packages | `NETWARE_AUTHENTICATION_PACKAGE_V1_0`, `Wave`, `Setuid`, `ACRONIS_RELOGON_AUTHENTICATION_PACKAGE`... | 27 to 911 each | dropped by the human filter |

**`logon_type`:** `Network` (from another host, 845,706,092 raw rows), `Service`, `Unlock`, `Interactive`
(at the keyboard), `Batch` (scheduled task), `NewCredentials`, `NetworkCleartext`, `RemoteInteractive` (RDP),
`CachedInteractive`, `?` (147,250,039 raw rows), `N/A` (clean layer only, 68,000,220 rows). `Service` and `Batch` are
usually not people.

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
| user / host / edge tables | curated | not built yet | - | - | TV3 | planned (step 3) |

- Raw is read-only.
- `flows`, `dns`, `proc` and `redteam` have no separate clean copy: they contain no `?` and no NULL, so clean equals raw.
  Read them from the raw folders.
- Storage: local Parquet today. The shared HDFS store (TV2) is not available yet; update the path column when it is.
- Per-day row counts: `reports/clean/auth_clean_by_day.csv` (auth), `reports/data_check/coverage_by_day.csv` (auth, flows, dns),
  `reports/data_check/proc_coverage_by_day.csv` (proc).

## Clean layer for `auth`

Same 10 columns as raw. Four steps, one SQL file each in `pipeline/clean/`, each step counted per day:

| Step | File | Rule | Rows after (58 days) |
|---|---|---|---|
| 0 | - | Raw | 1,051,430,459 |
| 1 | `auth_01_filter_human.sql` | Keep `Success` only; drop machine accounts (`...$`), SYSTEM, LOCAL SERVICE, NETWORK SERVICE, ANONYMOUS LOGON and user `?` in `src_user` (same as `HUMAN_OK`) | 331,860,902 |
| 2 | `auth_02_na_by_event.sql` | `?` in `auth_type` / `logon_type` becomes `N/A` unless the event is `LogOn` | 331,860,902 (values change, rows do not) |
| 3 | `auth_03_merge_auth_type.sql` | Merge truncated `MICROSOFT_AUTHENTICATION_PACKAGE_V1_0` spellings; a one-character `auth_type` becomes `?` | 331,860,902 (values change, rows do not) |
| 4 | `auth_04_dedupe.sql` | Drop rows identical in every column (none found) | 331,860,902 |

Result: 68.4% of raw rows removed (all in step 1), 0 duplicates, 0 failures, 0 machine or system accounts in `src_user`,
3 `LogOn` rows with `?` (1 in `auth_type`, 2 in `logon_type`). `dst_user` can still be a machine account.

## Known traps

- **Use `LogOn` only** for host, edge and fan-out tables. `TGS` rows can have `dst_comp` = `TGT` or a user ID
  (4,639,357 rows), and `AuthMap` rows have a machine account as `dst_user` (3,285,366 rows). `LogOn` rows have neither problem
  (57 machine `dst_user` rows, no non-host `dst_comp`).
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
