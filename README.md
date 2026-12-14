# Detecting lateral movement in the LANL dataset

This repo holds the data pipeline, analysis and dashboard code. It includes the dataset feasibility
checks and reports, plus the local HDFS cluster and verified raw/clean import tooling.

How the team works on the repo (setup, branches, commits) is in [CONTRIBUTING.md](CONTRIBUTING.md).
TV2's B1–B6 work is consolidated on the `manh-dev` branch.

## Data

[Comprehensive, Multi-Source Cyber-Security Events](https://csr.lanl.gov/data/cyber1/) from Los Alamos
National Laboratory: 58 days of auth, flows, DNS, process and red team logs, released under CC0.
Request access through the form on that page. The data is not stored in this repo.

## Data catalog

Snapshot: 10 Dec 2026 for TV3 tables; TV2 analysis added 14 Dec 2026. [Machine-readable catalog](docs/data_catalog.csv),
[column names and types](docs/data_dictionary.md), and [storage instructions](docs/hdfs.md).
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

These three tables were built and checked on TV2's laptop on 14 Dec 2026 from
checksum-verified HDFS exports. Paths are relative to `<LANL_CURATED>`; they
remain outside Git and HDFS, alongside the existing TV3 curated tables.

| Table | Unique key | Rows | Parquet path | Built from |
|---|---|---:|---|---|
| tv2_network_hourly | `hour_bin` | 1,392 | `tv2/network_hourly.parquet` | Clean auth LogOn + raw flows |
| tv2_network_acf | `metric, regime, lag_hours` | 701 | `tv2/network_acf.parquet` | Hourly series, separated by collection regime |
| tv2_scaling_runs | `engine, days, repeat` | 45 | `tv2/scaling_results.parquet` | Equal-input pandas/DuckDB/local Spark experiment |

The [TV2 B5/B6 report](reports/tv2/b5-b6.md) records actual results and limits.
The [analysis runbook](docs/tv2-analysis.md) defines the columns, causal reference
bands and reproducible benchmark. These are descriptive rhythm and performance
results, rather than attack detections.

### Reference tables for TV3

| File | Unique key | Rows | Meaning |
|---|---|---:|---|
| [ports_iana.csv](references/ports_iana.csv) | `port, transport` | 662 | IANA candidate services/status for 331 numeric ports, TCP and UDP |
| [ip_protocols.csv](references/ip_protocols.csv) | `protocol_number` | 4 | ICMP, TCP, UDP and IPv6 encapsulation; only TCP/UDP use the port lookup |
| [logon_types.csv](references/logon_types.csv) | `lanl_value` | 14 | Windows logon IDs/names plus the project's `?` and `N/A` markers |

The reference snapshot is dated 10 Dec 2026. It covers all 325 numeric port
values observed in this dataset plus six background reference ports. IANA
aliases share one row, preventing a lookup join from multiplying events.
`N<k>` is anonymized, not a numeric port. Registered service names are candidate
labels, not proof of an application or an attack. See [safe joins, meanings and
source provenance](docs/reference-lookups.md).
Validation and handoff scope are recorded in the [TV2 b3/b4 report](reports/tv2/b3-b4.md).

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
| LANL archives → five raw sources | [converter](checks/lanl_check.py), `convert` / `convert --only proc` | Preserve supplied values; partition by `day=(time-1)//86400+1` |
| raw.auth → clean.auth | [runner](pipeline/run_clean_auth.py), [four SQL steps](pipeline/clean/) | Human successes; contextual `?` → `N/A`; merge truncated package names; deduplicate |
| raw.flows + calendar → flow_coverage | [step 00](pipeline/curated/00_flow_coverage.sql) | Compare daily flow count with median of days 1–15 |
| clean.auth → edge_day | [step 01](pipeline/curated/01_edge_day.sql) | `LogOn` only; retain local logons with `is_local` |
| edge_day + flows + coverage → host_day | [step 02](pipeline/curated/02_host_day.sql) | Remote auth counts; flow values NULL when unmeasured |
| edge_day → edge / dim_user | [step 03](pipeline/curated/03_edge.sql), [step 04](pipeline/curated/04_dim_user.sql) | Whole-period aggregates |
| edge_day + host_day → dim_host | [step 05](pipeline/curated/05_dim_host.sql) | Whole-period role heuristic; avoid future information in temporal models |
| Prepared raw/clean → shared HDFS | [raw loader](pipeline/load_raw.py), [clean receiver](pipeline/receive_clean.py) | Byte-preserving import with full read-back SHA-256 |
| Shared HDFS → TV2 hourly/ACF | [exporter](pipeline/export_tv2_inputs.py), [rhythm analysis](analysis/network_rhythm.py) | Verify inputs; LogOn only; separate flow coverage regimes; past-only bands |
| Same exported inputs → TV2 scaling | [benchmark](analysis/run_scaling.py), [worker](analysis/scaling_worker.py) | Fresh processes; equal query; per-run correctness hash and resource outcomes |

Raw dns/proc remain available for later work; they do not feed the current six
curated tables. Reference files are supplied for TV3's enrichment, rather than
already being inputs to its current SQL. Code and metadata are versioned here;
data and generated per-run evidence stay outside Git.

## Setup

Python 3.11 or newer (pandas 3 and NumPy 2.4 need it). Versions are pinned to the ones used for the reports.

```
conda create -n lanl python=3.11
conda activate lanl
pip install -r requirements.txt
```

For TV2's local Python environment, external data paths and Docker/ARM64 setup,
see [docs/tv2-setup.md](docs/tv2-setup.md).

## TV2 V1 / V9 preview

Install `requirements-tv2.txt`, obtain the derived data package from the group's
Drive and put its `tv2/` directory under `<LANL_CURATED>` (the default is sibling
`lanl-data/curated/`). Start the two-view preview with:

```bash
.venv/bin/python -m streamlit run dashboard/tv2_app.py --server.address 127.0.0.1 --server.port 8502 --browser.gatherUsageStats false
```

V1 shows hourly activity, historical reference bands and autocorrelation. V9
shows 45 real benchmark outcomes, including memory-budget stops. Both modules
implement TV5's `render()` contract; registration in TV5's complete dashboard is
the TV5 B4 integration handoff. See [reproduction and data contracts](docs/tv2-analysis.md).

## HDFS

The local cluster has one NameNode, three DataNodes and replication 2. Start it with
`./infra/hdfs up -d --wait --wait-timeout 120`, then open the NameNode UI at
[localhost:9870](http://localhost:9870/).
See [docs/hdfs.md](docs/hdfs.md) for data import, checksum verification and shutdown commands.
The [TV2 handoff](docs/tv2-handoff.md) explains the shared-store workflow and links to the Drive data.
The [TV2 b1 report](reports/hdfs/tv2-b1.md) records the verified raw and clean import.
The [TV2 b2 report](reports/hdfs/tv2-b2.md) verifies reads during a one-DataNode outage and recovery.

## Running the checks

`<gz>` is the folder with the downloaded `.txt.gz` files, `<out>` is where Parquet files and reports go
(about 11 GB). Add `--memory-limit 14GB` on machines with 16 GB of RAM.

```
python checks/lanl_check.py quick   --data-dir <gz> --out <out>
python checks/lanl_check.py convert --data-dir <gz> --out <out>
python checks/lanl_check.py full    --data-dir <gz> --out <out>
python checks/lanl_probe.py       --out <out>
python checks/lanl_followup.py    --out <out>
python checks/lanl_lead_check.py  --out <out>
python checks/lanl_check.py convert --only proc --data-dir <gz> --out <out>
python checks/lanl_proc_check.py  --out <out>
python checks/lanl_spread_check.py --out <out>
```

| Script | What it checks | Writes |
|---|---|---|
| `lanl_check.py quick` | Files present and readable, row sample | `report_quick.md` |
| `lanl_check.py convert` | Converts `.txt.gz` to Parquet partitioned by day | `auth/`, `flows/`, `dns/`, `redteam/`, `report_convert.md` |
| `lanl_check.py full` | Coverage per day, label match, noise accounts, daily rhythm, new-edge signal, NTLM bias, ports | `report_full.md`, `coverage_by_day.csv` |
| `lanl_probe.py` | Red team edges, new edges per day, flows and DNS around red team steps, SMB/RPC fan-out | `report_probe.md`, `new_edges_by_day.csv` |
| `lanl_followup.py` | What `?` means per event type; how much of the main attacker host's activity the labels cover | `report_followup.md`, `attacker_host_by_day.csv` |
| `lanl_lead_check.py` | Per-day timing of one source host, to rule out day-boundary artifacts | prints to the console |
| `lanl_proc_check.py` | Process data per day and host; whether red team logons are followed by process starts on the target (any, under the same account, new to the host) compared with normal logons; size of the user-hour table for the model | `report_proc.md`, `proc_coverage_by_day.csv` |
| `lanl_spread_check.py` | Prototype of the Q4 spread tree: from the main red team source host, follow remote logons hop by hop and compare the hosts reached with the labels, for several depths, time windows and new-edge filters | `report_spread.md`, `spread_summary.csv` |

`convert` takes about 17 minutes on a laptop and skips proc. `convert --only proc` adds it and rewrites
`report_convert.md`, so keep a copy of the earlier report first.
`lanl_spread_check.py` also writes row-level files to `<out>/spread/`; they stay outside the repo like the Parquet data.

## Building the clean and curated layers

The clean layer keeps successful authentication events of people from raw auth, marks `?` as N/A where the field does not apply,
merges truncated authentication types and drops duplicate rows (`pipeline/clean/`). The curated layer builds the
edge, host-day, user and host tables from the clean `LogOn` events and the raw flows (`pipeline/curated/`).

```
python pipeline/run_clean_auth.py --out <out> --memory-limit 14GB --stats reports/clean/auth_clean_by_day.csv
python pipeline/run_curated.py    --out <out> --memory-limit 14GB --stats reports/curated/curated_by_day.csv
python pipeline/check_curated.py  --out <out>
```

They write `<out>/clean/auth/` and `<out>/curated/`. Tables and columns are described in
[docs/data_dictionary.md](docs/data_dictionary.md). Failed logons are not in the clean layer; read them from raw
auth if needed.

## Layout

```
checks/      data checks run before the project started (done)
pipeline/    cleaning, integration, loading into HDFS
analysis/    features, scoring, spread graph, evaluation
dashboard/   Streamlit app, one module per view
infra/       docker-compose for the HDFS cluster
references/  static IANA and Windows lookup tables for integration
docs/        data dictionary, glossary, alert review checklist
reports/     outputs worth keeping, never raw data
```

Folders other than `checks/`, `docs/`, `pipeline/` and `reports/` are created when their first file goes in.

## Reports

`reports/data_check/` has the outputs of the runs on 19–21 Nov 2026 over all 58 days, and the spread tree
prototype run on 9 Dec 2026.
The findings are summarised as rounds 1–10 of the iteration log in the project plan.
