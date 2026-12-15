# Detecting lateral movement in the LANL dataset

This repo holds the data pipeline, analysis and dashboard code. It includes the dataset feasibility
checks and reports, plus the local HDFS cluster and verified raw/clean import tooling.

How the team works on the repo (setup, branches, commits) is in [CONTRIBUTING.md](CONTRIBUTING.md).

## Data

[Comprehensive, Multi-Source Cyber-Security Events](https://csr.lanl.gov/data/cyber1/) from Los Alamos
National Laboratory: 58 days of auth, flows, DNS, process and red team logs, released under CC0.
Request access through the form on that page. The data is not stored in this repo.

## Data catalog

See the [table catalog and lineage](docs/data_catalog.md) for counts, keys,
owners and storage paths; the [CSV catalog](docs/data_catalog.csv) is machine-readable.

For TV2's local Python environment, external data paths and Docker/ARM64 setup,
see [docs/tv2-setup.md](docs/tv2-setup.md).

## HDFS

The local cluster has one NameNode, three DataNodes and replication 2. Start it with
`./infra/hdfs up -d --wait --wait-timeout 120`, then open the NameNode UI at
[localhost:9870](http://localhost:9870/).
See [docs/hdfs.md](docs/hdfs.md) for data import, checksum verification and shutdown commands.
The [HDFS runbook](docs/hdfs.md#shared-store-workflow) explains how the team uses the shared store.
The [TV2 b1 report](reports/hdfs/tv2-b1.md) records the verified raw and clean import.
The [TV2 b2 report](reports/hdfs/tv2-b2.md) verifies reads during a one-DataNode outage and recovery.

## Setup

Python 3.11 or newer (pandas 3 and NumPy 2.4 need it). Versions are pinned to the ones used for the reports.

```
conda create -n lanl python=3.11
conda activate lanl
pip install -r requirements.txt
```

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

`tests/` contains automated tests; `checks/` contains the original dataset feasibility scripts.

## Reports

`reports/data_check/` has the outputs of the runs on 19–21 Nov 2026 over all 58 days, and the spread tree
prototype run on 9 Dec 2026.
The findings are summarised as rounds 1–10 of the iteration log in the project plan.
