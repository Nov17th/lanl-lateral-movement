# Data contract: clean and curated layers

This document defines what TV3 guarantees for the `clean` and `curated` Parquet layers, how consumers verify them before reading, and what the contract does **not** guarantee. The machine-readable contract lives in [`pipeline/contract.py`](../pipeline/contract.py); column meanings live in [`docs/data_dictionary.md`](data_dictionary.md).

## Answer to TV5 (`docs/migrations.md`)

TV5 asked TV3 to confirm verified `clean/auth` partitions and matching `curated/edge.parquet` (`src_user`, `src_comp`, `dst_comp`, `is_local`, `first_time`), including their build scripts, day coverage, and verification status.

- **`clean/auth`** is built by `pipeline/run_clean_auth.py` from `pipeline/clean/auth_01..04_*.sql` and covers all **58 days** (`day=1..58`, `331,860,902` human-success rows, `124,409,154` `LogOn` rows). It contains no `Fail` rows, no machine/built-in accounts in `src_user`, no duplicates, and stores `day` inside each Parquet file.
- **`curated/edge.parquet`** (and the other five curated tables) are built by `pipeline/run_curated.py` from `pipeline/curated/00..05_*.sql`, using `clean/auth` `LogOn` events and raw `flows`. `edge.parquet` exposes `src_user`, `src_comp`, `dst_comp`, `is_local`, `first_time`, `first_day`, `last_day`, `n_days`, `n_logon`, and `n_ntlm` (`435,282` rows, summing to `124,409,154` `LogOn` rows).
- Manifests (`<LANL_OUT>/{clean,curated}/_manifest.json`) tie each layer to its git commit, SQL rule SHA-256 hashes, Parquet metadata (schema hash, rows per day, footer SHA-256), and — for curated — the upstream `clean` manifest fingerprint.
- Persisted check results live in `reports/clean/checks.json` (`C01`–`C31`) and `reports/curated/checks.json` (`K01`–`K27`). Counts-only manifest copies live in `reports/lineage/{clean,curated}_manifest.json` (no absolute paths, no per-file maps).
- Note on earlier inspection: if a consumer's local `clean/auth` folder still holds raw failures or machine accounts, run `pipeline/verify_layer.py` against that folder; it will report `UNVERIFIED` or `STALE` rather than silently reading stale files.

## Contracted tables

| Layer | Table | Path under `<LANL_OUT>` | Partitioning | Primary key | Days | Builder |
| --- | --- | --- | --- | --- | --- | --- |
| `clean` | `auth` | `clean/auth` | `day` | none (deduped across all 10 cols) | 1–58 | `pipeline/run_clean_auth.py` |
| `curated` | `flow_coverage` | `curated/flow_coverage.parquet` | single file | `(day)` | 1–58 | `pipeline/run_curated.py` |
| `curated` | `edge_day` | `curated/edge_day` | `day` | `(day, src_user, src_comp, dst_comp)` | 1–58 | `pipeline/run_curated.py` |
| `curated` | `host_day` | `curated/host_day` | `day` | `(day, host)` | 1–58 | `pipeline/run_curated.py` |
| `curated` | `edge` | `curated/edge.parquet` | single file | `(src_user, src_comp, dst_comp)` | 1–58 | `pipeline/run_curated.py` |
| `curated` | `dim_user` | `curated/dim_user.parquet` | single file | `(src_user)` | 1–58 | `pipeline/run_curated.py` |
| `curated` | `dim_host` | `curated/dim_host.parquet` | single file | `(host)` | 1–58 | `pipeline/run_curated.py` |

`flows`, `dns`, `proc`, and `redteam` have no separate TV3 clean copy; `check_clean.py` validates them read-only from raw.

## What `VERIFIED` guarantees

When `verify_layer` returns `VERIFIED`, all of the following hold:

1. **Schema:** Every table matches its declared column names, order, and DuckDB types in `pipeline/contract.py` (with `day` stored inside partitioned Parquet files).
2. **Rules and lineage:** Every TV3 rule `.sql` file on disk matches the SHA-256 recorded in `_manifest.json`. For `curated`, `clean/_manifest.json` and the live `clean/auth` files both match `upstream.clean_manifest_fingerprint`.
3. **File consistency:** Every table's file set, row counts per day, file sizes, and Parquet footer SHA-256 hashes match `_manifest.json`.
4. **Checks passed:** `reports/{clean,curated}/checks.json` ran against the exact manifest fingerprint, covers all manifest days, and has zero `FAIL` checks.

## How to verify before reading

**CLI**

```bash
python pipeline/verify_layer.py --out <LANL_OUT> --layer clean
python pipeline/verify_layer.py --out <LANL_OUT> --layer curated
python pipeline/verify_layer.py --out <LANL_OUT> --layer all --json
```

Exit code is `0` only when every requested layer is `VERIFIED`.

**Python**

```python
from pipeline.verify_layer import verify

result = verify(lanl_out, "curated")
if result["status"] != "VERIFIED":
    raise RuntimeError(f"curated layer is {result['status']}: {result['reasons']}")
```

| Status | Meaning |
| --- | --- |
| `VERIFIED` | Live files, SQL rules, upstream fingerprint, and `checks.json` match and all checks passed. |
| `STALE` | Files, schemas, SQL rules, upstream `clean` layer, or `checks.json` fingerprint/day coverage changed since the last verified run. `reasons` names the differing tables, days, or files. |
| `FAILED` | Manifest matches the live files, but at least one check in `checks.json` has status `FAIL`. |
| `UNVERIFIED` | `_manifest.json` or `checks.json` is missing or unreadable. |

To regenerate manifests or checks after a rebuild:

```bash
python pipeline/run_clean_auth.py --out <LANL_OUT> --manifest-only
python pipeline/run_curated.py --out <LANL_OUT> --manifest-only
python pipeline/check_clean.py --out <LANL_OUT> --memory-limit 14GB --json
python pipeline/check_curated.py --out <LANL_OUT> --memory-limit 14GB --json
```

## What this contract does not guarantee

- **Not a full-byte checksum:** `verify_layer` checks Parquet metadata, file sizes, and Parquet footer SHA-256 hashes so it runs quickly without rescanning 332M rows. Rare bit flips inside data pages that leave the footer, size, and schema untouched are not detected by `verify_layer` alone.
- **Not a fix for LANL source limits:** Source coverage gaps (`flows` complete on days 1–15 and partial on 16–23; `dns` missing days 25–26), NTLM bias in `redteam`, the 34 kept duplicate rows in `redteam`, and the heuristic nature of `dim_host.role` remain dataset limits documented in `docs/data_dictionary.md`.
- **Failed logons are not in `clean/auth`:** Consumers needing failure rates must read raw `auth` directly (`outcome = 'Fail' AND NOT NOISE_USER_SQL`).
- **Local/external copies without manifests:** Copies missing `_manifest.json` always report `UNVERIFIED`.
- **TV6 artifacts:** TV6's `proc` clean files and `logon_proc` / `machine_groups` outputs are outside this contract and use their own manifests under `reports/tv6/`.
