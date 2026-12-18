# TV6: proc, Isolation Forest, V6, process tab (V4), ML line (V7)

TV6's part of the plan: b1 loads `proc`, b2 joins `proc` with `auth`, b3 Isolation Forest, b4 V6 (machine groups),
b5 the process tab in V4, b6 the ML line on V7, b7 report and slides. The code follows the repo's shared layout:
`pipeline/` cleaning and integration, `analysis/` models and evaluation, `dashboard/` the views, `reports/tv6/` the
results.

## Setup

```bash
python3.11 -m venv .venv-tv6
.venv-tv6/bin/pip install -r requirements.txt -r requirements-dashboard.txt scikit-learn==1.9.1 networkx==3.6.1
export LANL_OUT=<the team's Parquet folder>   # holds auth/, proc/, redteam/, and TV3's clean/ and curated/
# export LANL_DATA=<a separate folder>         # optional: keeps clean/proc/ and curated/tv6/ outside LANL_OUT
```

By default TV6's tables (`clean/proc/`, `curated/tv6/`) sit in `$LANL_OUT` itself, next to TV3's `clean/` and
`curated/`: V4 and the process tab read the same folder (agreed with TV5, 18/12). The commands below write to
`${LANL_DATA:-$LANL_OUT}`: the separate folder when `LANL_DATA` is set, else `$LANL_OUT`. Each step deletes and
rewrites only TV6's own folders (`clean/proc/`, `curated/tv6/...`) and never touches anyone else's data.

scikit-learn and networkx are not yet in the team's `requirements.txt`. b1, b2 and b4 were rerun on 18/12 with these
versions (duckdb 2.0.0, pandas 3.1.1, pyarrow 26.0.1, networkx 3.6.1): every table has the same rows as in the earlier
run (duckdb 2.0.1, pandas 3.0.2) and every count in the reports is the same; only the Parquet bytes differ, so the
sha256 in their manifests and in the hand-off to TV2 changed. b3 and b6 still come from the earlier environment
(duckdb 2.0.1, pandas 3.0.2, pyarrow 24.0.0, scikit-learn 1.9.1, recorded in their `manifest.json`); they are rerun
with TV4's code once it is on main (below).

TV3's clean and curated layers must already be in `$LANL_OUT` (run `pipeline/run_clean_auth.py` and
`pipeline/run_curated.py`, see the README). b3 and b6 need TV4's code (`analysis/feature_spec.py`,
`analysis/evaluate_q6.py`, branch `hung-dev`). The numbers in `reports/tv6/isolation_forest/` and
`reports/tv6/evaluate_ml/` come from commit `57d5308` of that branch (recorded in the two steps' `manifest.json`).
Until the branch is merged into main, pass `--src <checkout of hung-dev at commit 57d5308>`, and run TV4's commands
first (see `docs/tv6-iteration-log.md`, section 5). From commit `e14f2c8` (17/12) TV4 changed how the threshold is set,
how catches and latency are counted, and one feature input, so a run on that version gives other numbers; b3 and b6
are rerun once TV4's code is on main.

## Run, in order (from the repo root)

| Step | Command | Time | Data output | Report |
|---|---|---|---|---|
| b1 | `python -I pipeline/run_clean_proc.py --raw "$LANL_OUT/proc" --ref "$LANL_OUT" --out "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~45 s | `clean/proc/`, `curated/tv6/{host_proc,proc_rarity}` | `reports/tv6/clean_proc/` |
| b2 | `python -I pipeline/run_logon_proc.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~40 min with duckdb 2.0.0 (~2.5 min with 2.0.1) | `curated/tv6/{proc_new_flags,logon_proc,host_hour_proc,user_hour_proc}`, `curated/tv6/c17693_hosts.csv` (names hosts, so it stays in the data folder and is not committed) | `reports/tv6/logon_proc/` |
| b3 | `python -I analysis/isolation_forest.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~5 min | `curated/tv6/b3/` | `reports/tv6/isolation_forest/` |
| b4 | `python -I analysis/machine_groups.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~20 s | `curated/tv6/b4/` | `reports/tv6/machine_groups/` |
| b6 | `python -I analysis/evaluate_ml.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"` | ~5 s | `curated/tv6/b6/eval_if_curves.parquet` | `reports/tv6/evaluate_ml/` |
| b1 hand-off to TV2 | `python -I pipeline/make_proc_handoff.py --data "${LANL_DATA:-$LANL_OUT}"` | ~30 s | | `reports/tv6/handoff/` |

- Dependencies: b2 needs b1; b3 needs b2 and TV4's outputs; b6 needs b3 and TV4's evaluation outputs; b4 needs only
  TV3's curated layer. When an input changes, rerun that step and every step after it.
- Each step checks itself (PASS/FAIL in `checks.json`). If a check FAILs, the earlier outputs are kept.
- `manifest.json` records the inputs, the library versions and the sha256 of the outputs (lineage). Pass
  `--lanl-out` and `--data` as paths relative to the repo root (for example `../data/processed/out`) so that no
  machine path ends up in a committed manifest. `report.md` is the version for readers, written by the script, not
  edited by hand.
- No step reads the red team labels before the model or the machine-group map is written. Labels are used only for
  evaluation (b6, and the last part of b4).

## Dashboard (b4, b5, b6)

| File | Role |
|---|---|
| `dashboard/process_data.py`, `dashboard/views/process_tab.py` | The process tab in V4; shows only what is known at the "now" of the shared clock `dashboard/clock.py` (on main) |
| `dashboard/group_data.py`, `dashboard/views/host_groups.py` | V6: account × machine group matrix; the shared spread tree `analysis/spread.py` (as in V5), cut at the shared clock `dashboard/clock.py`; both are on main |
| `dashboard/page_text.py` | Chart titles (the finding) and subtitles, in V5's style; used by V6 and the process tab |
| `dashboard/ml_overlay.py` | The Isolation Forest lines added to TV4's V7 (`render(extra_curves=load_ml_curves())`) |
| `tests/test_*.py` (TV6's 5 files) | `unittest` tests on synthetic data, run with the team's command `python -m unittest discover -s tests` |

The views read TV6's tables from the folder V4 reads (`$LANL_OUT`, or `data/` when it is not set), unless `LANL_DATA`
is set; V6 also reads `$LANL_OUT/analysis/spread/remote_logon.parquet`, as V5 does (built once with
`python analysis/spread.py --out "$LANL_OUT"`, ~10 s). The tests of V6 and of the process tab skip themselves until
main's `analysis/spread.py`, `dashboard/spread_data.py` and `dashboard/clock.py` are there. The interface agreed with
TV5 and the two lines that wire the views into the app went to TV5 and the leader as a note; the leader adds them when
merging.

## Documents

| File | Content |
|---|---|
| `docs/tv6-data-dictionary.md` | Data dictionary of TV6's tables (for TV3 to merge into `docs/data_dictionary.md`) |
| `docs/tv6-iteration-log.md` | Iteration log: what was decided and why, what was added after seeing results, change ledger |
| `docs/tv6-viz-review.md` | V6 and the process tab reviewed against the course's visualization lectures |
