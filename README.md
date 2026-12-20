# Detecting lateral movement in the LANL dataset

This repo holds the dataset checks, the clean and curated data pipelines, the local HDFS cluster
and verified import tooling, the Q4 spread tree, and the dashboard and reports.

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

For the dashboard, also install `requirements-dashboard.txt` and run `python -m streamlit run dashboard/app.py`
from the repository root. V2, V4 and V5 read Parquet from `LANL_OUT`, defaulting to this repo's `data/` folder
when it is unset (see Spread tree below). The example and integration rehearsal use synthetic data, and a view not integrated yet
shows a placeholder.

V1 and V9 read the TV2 aggregates from `<LANL_OUT>/curated/tv2/` or `<LANL_CURATED>/tv2/`.
See [TV2 analysis and data preparation](docs/tv2-analysis.md). Use the controls above the V1 charts to select a metric
and start day. V1 follows the shared clock and reveals hourly totals as each hour ends.
V9 shows the stored benchmark results across input sizes.

The header clock starts at day 1 00:00, before any events. Open **Time settings** to set a day, hour and step, then use Play or Pause to explore V2, V4 and V5 as of
that simulated moment. V2 and V4 query only events at or before the clock; their last selected day can be partial.
The **SOC** switch under the clock sets who decides the alerts in this session: you, on duty (the default), or a
simulated team that is always right. See [Closed-loop SOC replay](docs/soc-loop.md).
V4 marks first observed remote visits using the curated edge table; local logons are shown separately.

### Sentinel dashboard

The dashboard opens on **Overview**, a supervisor command center in a shared dark theme.
The **Monitor** places V1's observed hourly logons and weekly historical range beside both V3
queues: account alerts and target host alerts. The 24, 72 or 168 hour window follows the replay
clock and includes completed hours only. Compact panels keep the chart and both queues visible
together on a desktop; tables scroll independently. **Inspect** pauses replay and opens the
alert-hour evidence, with actions to open its profile, spread tree or host communities.

**Monitor settings** controls the budget, queue order and priority notifications. High priority
defaults to an hourly score at least **2× its positive daily threshold** (configurable); this is
a review rule, not a confirmed attack or calibrated risk probability. New qualifying arrivals
in the visible window generate one grouped pop-up per forward replay step. Initial loads,
rewinds and filter changes are silent, and existing priority counts remain visible. Account and
host scores retain V3's Full scoring and past-only thresholds; their raw scores are not compared.
Missing inputs stay unknown. In particular, target host monitoring requires both
`tv4/alerts_host_day.parquet` and `tv4/alerts_host_hour.parquet`. Reload inputs after replacing exports.
The monitor uses Streamlit 1.68 or newer (already specified in `requirements-dashboard.txt`).

**Dataset intelligence** separates full-dataset coverage, detection evaluation and stored runtime
benchmarks from replay operations. **All workspaces** links to all nine views and shows which inputs
are present. Analysis views keep the selected investigation visible in the header.

Each workspace has focused analysis areas: rhythm and periodicity (V1), normalized activity patterns
and profile drilldown (V2), alert arrivals and queues (V3), authentication, first visits and process
evidence (V4), linked spread and host checklists (V5), community reach (V6), detection tradeoffs and
feature contributions (V7), coverage and cleaning impact (V8), and engine and concurrency comparisons (V9).
The shared styling is in `dashboard/theme.css`, `dashboard/ui.py` and `dashboard/style.py`; fonts use
local Inter, Segoe UI and monospace fallbacks without downloading external assets.

Switch between light and dark mode with **⋮ → Light / Dark** in the top-right corner.
Streamlit remembers the preference in your browser. Charts, tables, hover panels, and shared
headings follow the selected mode. The two palettes are configured in `.streamlit/config.toml`.

## Adding a dashboard view

1. Create a module under `dashboard/views/` with a `render()` function that draws the view; draw nothing at import
   time. `dashboard/views/example.py` is a small example.
2. Import it in `dashboard/app.py` and put `your_module.render` in place of its `None` in `VIEWS`. Leave
   `st.set_page_config` to the shell.
3. Style Plotly charts with `dashboard.style.style_figure(figure)`. Shared colors and layout are in
   `dashboard/style.py`, the theme in `.streamlit/config.toml`.
4. Handle missing and empty data explicitly, and do not treat missing coverage as zero. Give widgets unique keys.
5. Run the app from the repository root and check the view, its labels and its empty and error states. Agree the
   view's data and interface with TV5, who owns the dashboard, before wiring it in.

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
python pipeline/check_clean.py    --out <out>
python pipeline/run_curated.py    --out <out> --memory-limit 14GB --stats reports/curated/curated_by_day.csv
python pipeline/check_curated.py  --out <out>
python pipeline/run_quality.py    --out <out> --memory-limit 14GB
python pipeline/check_quality.py  --out <out>
python pipeline/run_q5.py         --out <out> --memory-limit 14GB
python pipeline/check_q5.py       --out <out>
python pipeline/run_review.py     --out <out> --memory-limit 14GB
python pipeline/check_review.py   --out <out>
```

They write `<out>/clean/auth/` and `<out>/curated/`. `run_quality.py` measures every source and writes small CSV files of
counts to `reports/quality/` (the data of dashboard view V8); it changes nothing in `<out>`. `run_q5.py` ranks the SMB/RPC fan-out of source hosts (days 1-23) and compares red team, alert
and ordinary hosts (`reports/q5/`, explained in [docs/q5_fanout.md](docs/q5_fanout.md)); it writes `<out>/q5/`. `run_review.py` answers the checklist questions for the shared alerts and the unlabelled logons of C17693 ([docs/review_c17693.md](docs/review_c17693.md); needs the TV4 top-50 table); it writes `<out>/tv3/` and counts to `reports/review/`. Tables and columns are described in
[docs/data_dictionary.md](docs/data_dictionary.md). Failed logons are not in the clean layer; read them from raw
auth (filter in the data dictionary). Each check script prints PASS/FAIL per check and exits with 1 on a failure.

## Spread tree (Q4)

`analysis/spread.py` starts from a suspected host or account at a given time and follows remote logons of people
forward: every logon from the seed, then only new edges (an account's first remote logon to a host) within 24 hours
after a host is reached. Each host is reached once, at the earliest time a path gets there, so the tree known at a
moment is the final tree cut at that moment. The tree starts 24 hours before the seed's time, because the flagged
step is often not the first move. The rules are in the script header, and the reason for each parameter is beside it.

```
python analysis/spread.py --out <out> --memory-limit 14GB
python -m unittest tests.test_spread
```

The first run builds `<out>/analysis/spread/remote_logon.parquet` from the clean layer. By default there is one tree
per red team source host, starting 24 hours before its first labelled step; `--seeds` takes a CSV of other seeds.
Trees are written to `<out>/analysis/spread/` and stay outside the repo.

View V5 (`dashboard/views/spread_graph.py`) draws the tree as known at the dashboard's clock, for the alert selected
in V3 or for any host or account seen so far, live from day 1 or as it stood when one of its alerts was raised, with
the hosts to check first, a time strip of hosts reached and the accounts used. It reads the same
`remote_logon.parquet` from `LANL_OUT`. With the SOC replay it leaves out the logons the SOC's cut-offs blocked,
names the hosts isolated and the accounts reset, now and earlier, from when to when, and, coloured by the red team
labels (evaluation), says how many hosts the tree would have reached without those cut-offs.

## Layout

```
checks/      data checks run before the project started (done)
pipeline/    cleaning, integration, loading into HDFS
analysis/    features, scoring, spread tree, evaluation
dashboard/   Streamlit app, one module per view
tests/       unit tests, run from the repo root with python -m unittest discover -s tests
infra/       docker-compose for the HDFS cluster
references/  static IANA and Windows lookup tables for integration
docs/        data dictionary, glossary, alert review checklist
reports/     outputs worth keeping, never raw data
```

## Reports

`reports/data_check/` has the outputs of the runs on 19–21 Nov 2026 over all 58 days, and the spread tree
prototype run on 9 Dec 2026. `reports/clean/` and `reports/curated/` have the row counts per day of the clean and
curated layer runs. `reports/q4/` has the check of Q4 against the red team labels (`analysis/evaluate_spread.py`):
how the labelled steps match auth, the labelled targets each tree reaches, and how high the check order puts them.
`analysis/attack_evidence.py` adds the counts behind the ATT&CK techniques of Q4 (`reports/q4/attack_*.csv`): the kind
of account, the authentication fields and the flows of the red team steps.
The findings are summarised as rounds 1–10 of the iteration log in the project plan.
