# Detecting lateral movement in the LANL dataset

An investigation dashboard for the LANL authentication, network and process logs. Overview and V1–V9 are integrated in one Streamlit app, with a shared simulated clock and an alert-to-profile-to-spread workflow (V3 → V4 → V5/V6).

The repository contains code, reference tables, tests and reports. LANL event data and generated Parquet tables are handed off separately and stay outside Git. Team workflow is in [CONTRIBUTING.md](CONTRIBUTING.md).

## Run the dashboard

Use Python 3.11 or newer. From the repository root, on macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dashboard.txt
export LANL_OUT="/path/to/lanl-data"
python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8503
```

On Windows PowerShell, activate with `.\.venv\Scripts\Activate.ps1` and set `$env:LANL_OUT = "C:\path\to\lanl-data"` before running Streamlit.

Replace the example data path with the folder holding the inputs below. A Git pull updates code; download the matching data handoff separately. Loading an existing dashboard package needs no running HDFS or Spark cluster. Those services are used for storage and benchmark reproduction.

The clock starts at **day 1 00:00**, before any events. Open the settings button beside Play to change the day, hour and step. **Day 4 09:00** is a useful investigation starting point. Views of live activity stop at the clock; evaluation views identify their historical scope. The SOC defaults to **On duty**, where you decide alerts. **Automatic team** simulates an always-correct investigator; its assumptions and limits are in [the SOC replay guide](docs/soc-loop.md).

## Dashboard data

The source is LANL's [Comprehensive, Multi-Source Cyber-Security Events](https://csr.lanl.gov/data/cyber1/): 58 relative days of auth, flows, DNS, process and red-team logs, released under CC0. Real calendar dates are not disclosed, and coverage differs by source. Obtain source access through LANL or use the team's prepared handoff.

Use one common `LANL_OUT` folder:

```text
<LANL_OUT>/
  clean/auth/day=N/                 human-success auth partitions
  clean/proc/day=N/                 process Starts for the process view
  curated/                         edge and other TV3 tables
    tv2/                           V1 aggregates and V9 measurements
    tv6/                           process features, groups and ML curves
  tv4/                             alert scores and evaluation curves
  analysis/spread/                  shared remote-logon table
  analysis/soc/                     compact SOC replay inputs
  redteam/day=N/                    supplied evaluation labels
```

| View / function | Main inputs under `LANL_OUT` | Preparation / reference |
| --- | --- | --- |
| V1 · Network rhythm | `curated/tv2/network_hourly.parquet`, `network_metadata.json` | [TV2 analysis](docs/tv2-analysis.md) |
| V2 · Hourly activity; V4 · Entity profile | `clean/auth/day=N/*.parquet`, `curated/edge.parquet` | [Data contract](docs/data_contract.md) |
| V3 · Alert queue | `tv4/alerts_user_day.parquet`, `alerts_user_hour.parquet`; corresponding `_post_review` tables when available | [Feature specification](docs/feature_spec.md); `analysis/score_anomalies.py`, `analysis/apply_exclusions.py` |
| V4 · Process activity | `clean/proc/`, `curated/tv6/logon_proc/`, `proc_new_flags.parquet`; optional `account_first_run.parquet` for the account signal | [TV6 runbook](docs/tv6.md) |
| V5 · Spread tree | `analysis/spread/remote_logon.parquet`; `redteam/` for evaluation examples | `analysis/spread.py`; [data dictionary](docs/data_dictionary.md) |
| V6 · Machine groups | V5's remote-logon table, `curated/tv6/b4_rolling/{host_group_by_day.parquet,b4_rolling_summary.json}`, `logon_proc/`, `proc_new_flags.parquet` | [TV6 runbook](docs/tv6.md) |
| V7 · Alert budget | `tv4/eval_q6_curves.parquet`; optional `curated/tv6/b6/eval_if_curves.parquet` for ML lines | `analysis/evaluate_q6.py`; [TV6 runbook](docs/tv6.md) |
| V8 · Data quality | Counts and check reports in `reports/quality/`, `reports/clean/`, `reports/curated/` and lineage metadata | [Data contract](docs/data_contract.md) |
| V9 · Engine scaling | `curated/tv2/scaling_results.parquet`, `scaling_metadata.json`; `three_config_results.parquet` for the completed three-configuration chart | [V9 experiment](docs/tv2-v9-three-config.md) |
| Overview / SOC replay | V1 aggregates, TV4 alert tables, `analysis/soc/{touch,entity_hours}.parquet`; remote-logon table for on-duty investigation | [SOC replay guide](docs/soc-loop.md) |

The catalog gives the full [table inventory and lineage](docs/data_catalog.md) ([CSV](docs/data_catalog.csv)); the [dictionary](docs/data_dictionary.md) defines columns, grain and coverage. Set `LANL_CURATED` only when TV2's curated root is separate, and `LANL_DATA` only when TV6's data root is separate. The normal layout above needs only `LANL_OUT`.

### Missing or outdated handoffs

- Check the data root and the required files for the selected view. A blank view at day 1 00:00 can be expected; a missing input is a separate issue. V3 can currently show an empty queue when its files are absent, so check the alert files before interpreting that as no alerts.
- Missing columns, such as `reason_text` in hourly alerts or `threshold_min` in evaluation curves, indicate an older data schema. Obtain a matching handoff or regenerate with the current producer scripts. Preserve the original handoff when rebuilding.
- After TV4 features and the required raw/curated context are available, rebuild the alert/evaluation outputs in order:

```bash
python analysis/score_anomalies.py --out "$LANL_OUT"
python analysis/apply_exclusions.py --out "$LANL_OUT" --apply-rules
python analysis/evaluate_q6.py --out "$LANL_OUT"
python analysis/evaluate_q6.py --out "$LANL_OUT" --suffix _post_review
```

After the remote-logon and alert inputs are ready, `python analysis/soc_inputs.py --out "$LANL_OUT"` builds the SOC inputs. The [TV6 runbook](docs/tv6.md) covers process/group tables and account first runs. Restart the app after replacing cached data packages. Missing flow or process coverage remains unknown rather than zero activity.

## Reproduce the data and experiments

Run builders only when preparing or rebuilding data. Read their input requirements and output/overwrite behavior first.

| Task | Entry point |
| --- | --- |
| Convert and inspect original logs | `python checks/lanl_check.py --help`; the other scripts in [checks/](checks/) profile coverage, labels and spread |
| Build human-success auth and curated tables | Commands below; [data contract](docs/data_contract.md) |
| Quality reports, fan-out and manual review | `pipeline/run_quality.py`, [Q5 guide](docs/q5_fanout.md), [review guide](docs/review_c17693.md) |
| HDFS setup, verified import and DataNode outage test | [HDFS runbook](docs/hdfs.md); [local setup](docs/tv2-setup.md) |
| V1 aggregates and initial engine measurements | [TV2 analysis](docs/tv2-analysis.md) |
| One-/two-host V9 measurements | [Three-configuration experiment](docs/tv2-v9-three-config.md), [Spark cluster runbook](docs/tv2-spark-cluster-benchmark.md), [Windows benchmark](docs/tv2-windows-v9-benchmark.md) |
| Process features, Isolation Forest and machine groups | [TV6 runbook](docs/tv6.md) |
| SOC replay inputs, policy and validation | [SOC replay guide](docs/soc-loop.md) |

```bash
python pipeline/run_clean_auth.py --out "$LANL_OUT" --memory-limit 14GB --stats reports/clean/auth_clean_by_day.csv
python pipeline/check_clean.py --out "$LANL_OUT"
python pipeline/run_curated.py --out "$LANL_OUT" --memory-limit 14GB --stats reports/curated/curated_by_day.csv
python pipeline/check_curated.py --out "$LANL_OUT"
```

Clean auth keeps successful events from accounts selected by the human-account rules, distinguishes missing from not-applicable values, merges truncated authentication package names and checks exact duplicates. Failed events and excluded accounts remain in raw. Curated logon tables use only `LogOn` events. See the dictionary for the scope and limitations of these filters.

HDFS holds raw and clean with replication 2; curated dashboard tables remain local. The development cluster runs one NameNode and three DataNodes on one laptop. Its DataNode-outage result does not establish NameNode HA or protection against loss of the physical host. V9's two-host Spark experiment uses verified local input mirrors, separately from that HDFS deployment. Benchmark reproduction also needs `python -m pip install -r requirements-tv2.txt` and the Java/Spark setup in its runbook.

## Tests and development

Run tests from the repository root:

```bash
python -m unittest discover -s tests
```

A view exposes `render()` with no arguments. Register it in `dashboard/app.py`'s `VIEWS`, keep page configuration and the shared clock in the shell, and use [dashboard/style.py](dashboard/style.py) for chart styling. Give widgets unique keys, respect the clock cutoff and distinguish missing coverage from zero. `dashboard/views/example.py` and `integration_rehearsal.py` are synthetic development examples outside the main menu.

```text
checks/      source-data profiling and conversion
pipeline/    cleaning, integration, contracts and HDFS loading
analysis/    features, scoring, spread, models and evaluation
dashboard/   Streamlit shell and views
tests/       automated checks
infra/       local Hadoop services
references/  versioned protocol, port and logon-type lookups
docs/        runbooks, schemas, data contract and investigation guidance
reports/     dated measurements and validation evidence
```

## Historical reports

Reports preserve the inputs, methods, versions and results of their recorded runs. Earlier baseline formulas, integration status and benchmark outcomes can differ from the current implementation. Use the current code and relevant runbook for reproduction, and retain the original report when rerunning an experiment.

The storage evidence is in [TV2 B1](reports/hdfs/tv2-b1.md) and [B2](reports/hdfs/tv2-b2.md); V1/V9 history is in [TV2 B5/B6](reports/tv2/b5-b6.md) and the [capacity recheck](reports/tv2/v9-capacity-recheck.md). Other profiling, cleaning, review, SOC and model results remain under `reports/`. [docs/migrations.md](docs/migrations.md) records an earlier integration handoff; its pending-work statements are historical, not the current dashboard status.
