# Fault-injection summary

Tested on an isolated day-2 sample (with red team steps, seed `42`), built with `pipeline/run_clean_auth.py` and `pipeline/run_curated.py`.
Raw data was never modified; only temporary copies under `data/_faults/` were touched.

## Overview

- **Faults injected:** 16
- **Caught by check runners (`check_clean` / `check_curated`):** 15/16
- **Flagged by `verify_layer` (non-VERIFIED):** 16/16
- **Caught by at least one check or `verify_layer`:** 16/16
- **Missed by both checks and `verify_layer`:** 0/16

## Results per fault

| ID | Fault | Layer | Checks that caught it | `verify_clean` | `verify_curated` | New check needed |
| --- | --- | --- | --- | --- | --- | --- |
| F01 | `duplicate_clean_rows` | clean | C02, C03, C14, K07, K08, K09 | STALE | STALE | – |
| F02 | `question_outside_logon` | clean | C06 | STALE | STALE | – |
| F03 | `machine_account_row` | clean | C02, C03, C05, K07, K08, K09, K11, K12, K13 | STALE | STALE | – |
| F04 | `system_account_row` | clean | C02, C03, C05, K07, K08, K09, K11, K13 | STALE | STALE | – |
| F05 | `failure_row` | clean | C02, C03, C04, K07, K08, K09, K10, K11, K13 | STALE | STALE | – |
| F06 | `truncated_auth_type` | clean | C10 | STALE | STALE | – |
| F07 | `missing_day_partition` | clean | C01, C02, C03, C04, C05, C06, C07, C08, C09, C10, C11, C12, C13, C14, C15, K07, K08, K09, K10, K11, K12, K13 | STALE | STALE | – |
| F08 | `renamed_column` | clean | C01, C03, C06, C07, C08, C09, C15, K07, K08, K09, K10, K11, K12, K13 | STALE | STALE | – |
| F09 | `changed_column_type` | curated | K26 | VERIFIED | STALE | – |
| F10 | `time_inconsistent_day` | clean | C13 | STALE | STALE | – |
| F11 | `dropped_redteam_step` | clean | C02, C03, C15, K07, K08, K09, K10, K13 | STALE | STALE | – |
| F12 | `silent_delete_1pct` | clean | C02, C03, C11, K07, K08, K09, K10, K11, K12, K13 | STALE | STALE | – |
| F13 | `edge_n_logon_off_by_one` | curated | K08 | VERIFIED | STALE | – |
| F14 | `duplicate_edge_key` | curated | K04, K08, K13 | VERIFIED | STALE | – |
| F15 | `post_manifest_tamper` | curated | none | VERIFIED | STALE | – |
| F16 | `edge_is_local_flipped` | curated | K27 | VERIFIED | STALE | K27 |

## Faults not caught by invariant checks

- **F15 `post_manifest_tamper`**: curated edge_day timestamp edited in place after manifest (same row count). Detected by `verify_layer` (`verify_clean=VERIFIED`, `verify_curated=STALE`) because the Parquet footer SHA-256 changed after the manifest was written even though row counts and timestamp invariants remained valid.

## Checks that did not fire on this suite

- **Always skipped on the day-2 sample (no `dns`/`proc` partitions copied):** C20, C21, C22, C23, C24, C25, C26, C27
- **Ran on day 2 but fired on 0 faults (not targeted by these 16 faults):** C16, C17, C18, C19, C28, C29, C30, C31, K01, K02, K03, K05, K06, K14, K15, K16, K17, K18, K19, K20, K21, K22, K23, K24, K25

Quiet checks cover guards for other columns/tables (for example `logon_type`, `flows` integrity, `redteam` raw schema, `host_day` NULL rules, `dim_user`, and `dim_host`). They are kept unchanged.
