# TV6: proc, Isolation Forest, V6, process tab (V4), ML line (V7)

TV6's part of the plan: b1 loads `proc`, b2 joins `proc` with `auth`, b3 Isolation Forest, b4 V6 (machine groups),
b5 the process tab in V4, b6 the ML line on V7, b7 report and slides. The code follows the repo's shared layout:
`pipeline/` cleaning and integration, `analysis/` models and evaluation, `dashboard/` the views, `reports/tv6/` the
results.

## Setup

```bash
python3.11 -m venv .venv-tv6
.venv-tv6/bin/pip install -r requirements.txt -r requirements-dashboard.txt
export LANL_OUT=<the team's Parquet folder>   # holds auth/, proc/, redteam/, and TV3's clean/ and curated/
# export LANL_DATA=<a separate folder>         # optional: keeps clean/proc/ and curated/tv6/ outside LANL_OUT
```

By default TV6's tables (`clean/proc/`, `curated/tv6/`) sit in `$LANL_OUT` itself, next to TV3's `clean/` and
`curated/`: V4 and the process tab read the same folder (agreed with TV5, 18/12). The commands below write to
`${LANL_DATA:-$LANL_OUT}`: the separate folder when `LANL_DATA` is set, else `$LANL_OUT`. Each step deletes and
rewrites only TV6's own folders (`clean/proc/`, `curated/tv6/...`) and never touches anyone else's data.

Every step was run on 18/12 with the team's versions (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6, pyarrow 26.0.1,
scikit-learn 1.9.1, networkx 3.6.1; each `manifest.json` records them). b1, b2 and b4 have the same rows and counts as
the earlier run on duckdb 2.0.1; only the Parquet bytes differ (DuckDB writes its version into each file), so their
sha256 and the hand-off to TV2 changed.

TV3's clean and curated layers must already be in `$LANL_OUT` (run `pipeline/run_clean_auth.py` and
`pipeline/run_curated.py`, see the README). b3 and b6 use TV4's code on main (`analysis/feature_spec.py`,
`analysis/alerting.py`, `analysis/evaluate_q6.py`) and TV4's outputs in `$LANL_OUT/tv4/`, so run TV4's steps first
(the full commands are at the top of each file): `run_features.py --source-mode clean`, `score_anomalies.py`,
`evaluate_q6.py`, then for V7's post-review line `export_manual_review.py`, `review_evidence.py`,
`apply_exclusions.py --apply-rules` and `evaluate_q6.py --suffix _post_review` (about 1 minute in all).
`review_evidence.py` reads `clean/` and `curated/` next to `$LANL_OUT`, not inside it; where they sit inside, point it
at a folder of links (`out`, `clean`, `curated`). The IF goes through TV4's threshold with no floor (`min_score=0`
in `alerting.causal_thresholds` and `evaluate_q6.budget_curves`; the z-score keeps the default 1.0); see
`docs/tv6-iteration-log.md`, section 13.

## Run, in order (from the repo root)

| Step | Command | Time | Data output | Report |
|---|---|---|---|---|
| b1 | `python -I pipeline/run_clean_proc.py --raw "$LANL_OUT/proc" --ref "$LANL_OUT" --out "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~45 s | `clean/proc/`, `curated/tv6/{host_proc,proc_rarity}` | `reports/tv6/clean_proc/` |
| b2 | `python -I pipeline/run_logon_proc.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~40 min with duckdb 2.0.0 (~2.5 min with 2.0.1) | `curated/tv6/{proc_new_flags,logon_proc,host_hour_proc,user_hour_proc}`, `curated/tv6/c17693_hosts.csv` (names hosts, so it stays in the data folder and is not committed) | `reports/tv6/logon_proc/` |
| account first runs | `python -I pipeline/run_account_first_run.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~2 s | `curated/tv6/account_first_run.parquet` (the process tab's "account new here") | `reports/tv6/account_first_run/` |
| b3 | `python -I analysis/isolation_forest.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~5 min | `curated/tv6/b3/` | `reports/tv6/isolation_forest/` |
| b4 | `python -I analysis/machine_groups.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~20 s | `curated/tv6/b4/` | `reports/tv6/machine_groups/` |
| b4 from past days only | `python -I analysis/machine_groups_rolling.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~5 min | `curated/tv6/b4_rolling/` (names hosts, so it stays in the data folder) | `reports/tv6/machine_groups_rolling/` |
| b6 | `python -I analysis/evaluate_ml.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"` | ~10 s | `curated/tv6/b6/eval_if_curves.parquet` | `reports/tv6/evaluate_ml/` |
| b3 without confirmed logons | `python -I analysis/isolation_forest_feedback.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"` | ~1.5 min | `curated/tv6/b3_feedback/eval_if_feedback.parquet` | `reports/tv6/isolation_forest_feedback/` |
| b1 hand-off to TV2 | `python -I pipeline/make_proc_handoff.py --data "${LANL_DATA:-$LANL_OUT}"` | ~30 s | | `reports/tv6/handoff/` |

- Dependencies: b2 needs b1; account first runs need b2 (the table comes from b1's clean proc alone, its report reads
  b2's tables), and b1 deletes them with the rest of `curated/tv6`, so rerun them after b1; b3 needs b2 and TV4's outputs; b6 needs b3 and TV4's evaluation outputs; b4 needs only
  TV3's curated layer; b4 from past days only (the maps V6 reads) needs b4 (its parameters, its maps and
  `reports/tv6/machine_groups/eval.csv`);
  b3 without confirmed logons needs b3, b6 and the SOC replay's inputs
  (`python analysis/soc_inputs.py --out "$LANL_OUT"`). When an input changes, rerun that step and every step after it.
- Each step checks itself (PASS/FAIL in `checks.json`). If a check FAILs, the earlier outputs are kept.
- `manifest.json` records the inputs, the library versions and the sha256 of the outputs (lineage). Pass
  `--lanl-out` and `--data` as paths relative to the repo root (for example `../data/processed/out`) so that no
  machine path ends up in a committed manifest. `report.md` is the version for readers, written by the script, not
  edited by hand.
- No step reads the red team labels before the model or the machine-group map is written. Labels are used only for
  evaluation (b6, and the last part of b4 and of b4 from past days only).

## Dashboard (b4, b5, b6)

| File | Role |
|---|---|
| `dashboard/process_data.py`, `dashboard/views/process_tab.py` | The process tab in V4; shows only what is known at the "now" of the shared clock `dashboard/clock.py` (on main); opened for an account, its hosts with the most logons followed by a new process first and busy shared servers (more than 20 logons per 10 min from all accounts) last; accounts new here (a human account's first program on the host within 10 min after its own remote logon into it; gray in the host's warm-up; from `curated/tv6/account_first_run.parquet`, without which the tab says so and shows the rest); with the SOC replay, without the logons its cut-offs blocked, and with the host's or account's cut-offs in the period |
| `dashboard/group_data.py`, `dashboard/views/host_groups.py` | V6: account × machine group matrix; the shared spread tree `analysis/spread.py` (as in V5), cut at the shared clock `dashboard/clock.py`; both are on main; without an alert from the queue, V5's start (`spread_graph.choose_start`: a red team example, or any host or account seen so far, live from day 1 or at one of its alerts); the machine groups of the clock's day, from the 14 days before it (`curated/tv6/b4_rolling/`); with the SOC replay, without the logons its cut-offs blocked, with V5's SOC line (`spread_data.soc_words`: the cut-offs in force and the lifted ones) and the hosts it keeps isolated marked |
| `dashboard/page_text.py` | Chart titles (the finding) and subtitles, in V5's style, and the SOC line over a view; used by V6 and the process tab |
| `dashboard/ml_overlay.py` | The Isolation Forest lines added to TV4's V7 (`render(extra_curves=load_ml_curves())`) |
| `analysis/isolation_forest_feedback.py` | The Isolation Forest trained without the logons the SOC replay confirmed: `FeedbackScorer` and `until_stable` for the replay (`docs/soc-loop.md`), and the comparison with b3 at each of V3's budgets |
| `tests/test_*.py` (TV6's 9 files) | `unittest` tests on synthetic data, run with the team's command `python -m unittest discover -s tests` |

The views read TV6's tables from the folder V4 reads (`$LANL_OUT`, or `data/` when it is not set), unless `LANL_DATA`
is set; V6 also reads `$LANL_OUT/analysis/spread/remote_logon.parquet`, as V5 does (built once with
`python analysis/spread.py --out "$LANL_OUT"`, ~10 s). The tests of V6 and of the process tab skip themselves until
main's `analysis/spread.py`, `dashboard/spread_data.py` and `dashboard/clock.py` are there. The interface agreed with
TV5 and the two lines that wire the views into the app went to TV5 and the leader as a note; the leader adds them when
merging.

The closed-loop SOC replay (`docs/soc-loop.md`) reaches V6 and the process tab once its inputs exist under
`$LANL_OUT/analysis/soc/` (`python analysis/soc_inputs.py --out "$LANL_OUT"`, under a minute here); until then both views
show the data as before. Both read the session's run as V5 does (`soc_replay.session_key`, `run_for`), in the mode of
the SOC switch under the clock.

## Documents

| File | Content |
|---|---|
| `docs/tv6-data-dictionary.md` | Data dictionary of TV6's tables (for TV3 to merge into `docs/data_dictionary.md`) |
| `docs/tv6-iteration-log.md` | Iteration log: what was decided and why, what was added after seeing results, change ledger |
| `docs/tv6-viz-review.md` | V6 and the process tab reviewed against the course's visualization lectures |
