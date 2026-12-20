# Data catalog

The standard team layout uses `LANL_OUT` as a common root, with raw sources at
the top and `clean/` and `curated/` underneath. The storage laptop's explicit
`LANL_CLEAN`/`LANL_CURATED` overrides retain its existing split layout. See the
[shared-store workflow](hdfs.md#shared-store-workflow).

Snapshot: 10 Dec 2026 for TV3 tables; TV2 analysis added 14 Dec 2026. [Machine-readable catalog](data_catalog.csv),
[column names and types](data_dictionary.md), and [storage instructions](hdfs.md).
TV1 prepares raw, TV3 prepares clean/curated, and TV2 maintains the shared HDFS
store. Reference tables below are maintained by TV2 for TV3's integration work.

On TV2's storage laptop, `LANL_OUT` is the local raw root, `LANL_CLEAN` is a
temporary clean import cache, and `LANL_CURATED` is the local curated root.
Raw and clean HDFS paths below are verified by TV2. Inside Docker, prefix them
with `hdfs://namenode:9000`; the host uses the CLI in the storage instructions.
Curated counts and key checks come from TV3's committed reports/dictionary
(`0abb087`); all six tables were listed on the group's Drive, including 58 day
folders each for edge_day and host_day. They have not been downloaded or rerun
on TV2's laptop. Curated remains Parquet outside HDFS.

### Raw and clean

One row is an event, without a declared primary key. Join fields are described
in the dictionary; identical raw rows can exist. In particular, redteam keeps
34 duplicate rows on purpose. Clean auth retains all event kinds passing the
human-success filter; only `LogOn` feeds the curated logon tables.

| Table | One row means | Rows | Days present | HDFS path | Prepared by |
|---|---|---:|---|---|---|
| raw.auth | Authentication event | 1,051,430,459 | 1–58 | `/lanl/raw/auth/` | TV1 |
| raw.flows | Network flow | 129,977,412 | 1–24, 27–30, 37 | `/lanl/raw/flows/` | TV1 |
| raw.dns | DNS lookup | 40,821,591 | 1–24, 27–58 | `/lanl/raw/dns/` | TV1 |
| raw.proc | Process start/end | 426,045,096 | 1–58 | `/lanl/raw/proc/` | TV1 |
| raw.redteam | Supplied attack-label row | 749 | 18 days within 2–30 | `/lanl/raw/redteam/` | TV1 |
| clean.auth | Human-success authentication event | 331,860,902 | 1–58 | `/lanl/clean/auth/` | TV3 |

Every path above contains `day=N/*.parquet`. Local raw is
`<LANL_OUT>/<source>/day=N/*.parquet`. A downloaded clean copy would be
`<LANL_CLEAN>/auth/day=N/*.parquet`; TV2 evicts verified staging files to save
disk, so that cache can be empty while HDFS is complete. For this TV3 snapshot,
clean flows/dns/proc/redteam are logical aliases of their raw paths and counts;
there are no separate clean copies of those four sources.

### Curated

The keys below are unique in TV3's reported full-period build. `day` is part of
the key only in the daily tables. Paths are relative to `<LANL_CURATED>`.

| Table | Grain / unique key | Rows | Parquet path | Built from |
|---|---|---:|---|---|
| flow_coverage | One day: `day` | 58 | `flow_coverage.parquet` | Raw flows + calendar 1–58 |
| edge_day | `day, src_user, src_comp, dst_comp` | 3,779,984 | `edge_day/day=N/*.parquet` | Clean auth `LogOn` |
| host_day | `day, host` | 482,894 | `host_day/day=N/*.parquet` | edge_day + raw flows + flow_coverage |
| edge | `src_user, src_comp, dst_comp` | 435,282 | `edge.parquet` | edge_day |
| dim_user | `src_user` | 11,442 | `dim_user.parquet` | edge_day |
| dim_host | `host` | 15,574 | `dim_host.parquet` | edge_day + host_day |

`is_local` is derived from the two hosts, rather than an extra independent key.
`flow_coverage` labels days 1–15 full, 16–23 partial, 24/27–30/37 sparse and the
remaining 29 days none. Host-day flow measurements are NULL on `none` days;
zero on a thin day only means none were observed. The project's Q1/Q5 flow
analysis uses days 1–23. Failed logons are read from raw auth. Red-team labels
are joined for evaluation and are not inputs to these six curated tables.

### TV2 analysis products

The first three tables were built and checked on TV2's laptop on 14 Dec 2026
from checksum-verified HDFS exports. The Mac V9 recheck and tuning tables were
added on 16–17 Dec. A four-row Windows summary and 18 physical-cluster Spark
runs are available. The three-configuration experiment was completed on
18 Dec with 54 correct runs over six load levels.
Paths are relative to `<LANL_CURATED>`; they
remain outside Git and HDFS, alongside the existing TV3 curated tables.

| Table | Unique key | Rows | Parquet path | Built from |
|---|---|---:|---|---|
| tv2_network_hourly | `hour_bin` | 1,392 | `tv2/network_hourly.parquet` | Clean auth LogOn + raw flows |
| tv2_network_acf | `metric, regime, lag_hours` | 701 | `tv2/network_acf.parquet` | Hourly series, separated by collection regime |
| tv2_scaling_runs | `engine, days, repeat` | 45 | `tv2/scaling_results.parquet` | Equal-input pandas/DuckDB/local Spark experiment |
| tv2_capacity_runs | `fanout, repeat, worker` | 45 | `tv2/capacity_results.parquet` | Concurrent DuckDB runs on the real 58-day snapshot |
| tv2_scale_runs | `engine, copies, repeat` | 18 | `tv2/scale_results.parquet` | DuckDB on labelled, time-shifted load-test copies |
| tv2_tuned_scale_runs | `duckdb_threads, copies, repeat` | 12 | `tv2/tuned_scale_results.parquet` | Mac DuckDB at 4 and 8 threads on 16×/32× load-test copies |
| tv2_windows_scale_summary | `copies` | 4 | `tv2/windows_scale_summary.parquet` | Reported median, range and peak RSS for three Windows runs per selected load level |
| tv2_spark_cluster_runs | `copies, repeat` | 18 | `tv2/spark_cluster_results.parquet` | Spark Standalone on Mac and Windows workers at 1×/2×/4×/8×/16×/32×, with V1 hash and task-location checks |
| tv2_three_config_runs | `configuration, copies, repeat` | 54 | `tv2/three_config_results.parquet` | DuckDB on one Mac, Spark on one Mac worker, and Spark on Mac and Windows workers at six matched load levels |

The [TV2 B5/B6 report](../reports/tv2/b5-b6.md) records actual results and limits.
The [V9 capacity recheck](../reports/tv2/v9-capacity-recheck.md) separates real
concurrency from synthetic input growth and compares single-host DuckDB with
the physical Spark cluster.
The [analysis runbook](tv2-analysis.md) defines the columns, causal reference
bands and reproducible benchmark. These are descriptive rhythm and performance
results, rather than attack detections.

### Reference tables for TV3

| File | Unique key | Rows | Meaning |
|---|---|---:|---|
| [ports_iana.csv](../references/ports_iana.csv) | `port, transport` | 662 | IANA candidate services/status for 331 numeric ports, TCP and UDP |
| [ip_protocols.csv](../references/ip_protocols.csv) | `protocol_number` | 4 | ICMP, TCP, UDP and IPv6 encapsulation; only TCP/UDP use the port lookup |
| [logon_types.csv](../references/logon_types.csv) | `lanl_value` | 14 | Windows logon IDs/names plus the project's `?` and `N/A` markers |

The reference snapshot is dated 10 Dec 2026. It covers all 325 numeric port
values observed in this dataset plus six background reference ports. IANA
aliases share one row, preventing a lookup join from multiplying events.
`N<k>` is anonymized, not a numeric port. Registered service names are candidate
labels, not proof of an application or an attack. See [safe joins, meanings and
source provenance](reference-lookups.md).
Validation and handoff scope are recorded in the [TV2 b3/b4 report](../reports/tv2/b3-b4.md).

## Lineage

```mermaid
flowchart TD
    S["LANL archives"] --> A
    S --> F
    S --> DNS["Raw dns · TV1"]
    S --> P["Raw proc · TV1"]
    S --> RT["Raw redteam · evaluation labels"]
    A["Raw auth · TV1"] --> C["Clean auth · TV3"]
    C --> L["auth_orient = LogOn"]
    L --> E["edge_day"]
    F["Raw flows · TV1"] --> V["flow_coverage"]
    D["Calendar: days 1–58"] --> V
    E --> H["host_day"]
    F --> H
    V --> H
    E --> G["edge"]
    E --> U["dim_user"]
    E --> M["dim_host"]
    H --> M
    L --> HR["TV2 hourly rhythm · V1"]
    F --> HR
    HR --> AC["TV2 within-regime ACF · V1"]
    C --> BM["TV2 equal-input scaling · V9"]
    F --> BM
    HR -. "correctness oracle" .-> BM
```

| Transformation | Reproducible code | Important rule |
|---|---|---|
| LANL archives → five raw sources | [converter](../checks/lanl_check.py), `convert` / `convert --only proc` | Preserve supplied values; partition by `day=(time-1)//86400+1` |
| raw.auth → clean.auth | [runner](../pipeline/run_clean_auth.py), [four SQL steps](../pipeline/clean/) | Human successes; contextual `?` → `N/A`; merge truncated package names; deduplicate |
| raw.flows + calendar → flow_coverage | [step 00](../pipeline/curated/00_flow_coverage.sql) | Compare daily flow count with median of days 1–15 |
| clean.auth → edge_day | [step 01](../pipeline/curated/01_edge_day.sql) | `LogOn` only; retain local logons with `is_local` |
| edge_day + flows + coverage → host_day | [step 02](../pipeline/curated/02_host_day.sql) | Remote auth counts; flow values NULL when unmeasured |
| edge_day → edge / dim_user | [step 03](../pipeline/curated/03_edge.sql), [step 04](../pipeline/curated/04_dim_user.sql) | Whole-period aggregates |
| edge_day + host_day → dim_host | [step 05](../pipeline/curated/05_dim_host.sql) | Whole-period role heuristic; avoid future information in temporal models |
| Prepared raw/clean → shared HDFS | [raw loader](../pipeline/load_raw.py), [clean receiver](../pipeline/receive_clean.py) | Byte-preserving import with full read-back SHA-256 |
| Shared HDFS → TV2 hourly/ACF | [exporter](../pipeline/export_tv2_inputs.py), [rhythm analysis](../analysis/network_rhythm.py) | Verify inputs; LogOn only; separate flow coverage regimes; past-only bands |
| Same exported inputs → TV2 scaling | [benchmark](../analysis/run_scaling.py), [worker](../analysis/scaling_worker.py) | Fresh processes; equal query; per-run correctness hash and resource outcomes |

Raw dns/proc remain available for later work; they do not feed the current six
curated tables. Reference files are supplied for TV3's enrichment, rather than
already being inputs to its current SQL. Code and metadata are versioned here;
data and generated per-run evidence stay outside Git.
