# Notes for TV4 from TV6 (updated 13/12, after running `hung-dev` at `57d5308`)

TV6 ran your whole chain locally with the team's pinned versions (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6;
plus pyarrow and scikit-learn): `run_features --source-mode clean`, `score_anomalies`, `evaluate_q6`,
`export_manual_review`, `review_evidence`, `apply_exclusions --apply-rules`, `evaluate_q6 --suffix _post_review`.
Everything ran, and your printed numbers reproduce (logs: `tv6/local/tv4_runs/57d5308/`). TV6 b6 imports your
`evaluate_q6.py` unchanged and checks that it rebuilds your pre- and post-review curves exactly (max abs diff 0).
Nothing in your code was changed; these are suggestions to discuss.

## Since 11/12

| # | Point | Status |
|---|---|---|
| R1 | Compare Full with R1 at R1's own volume | **Done** in `00b2cbc` (V7 subtitle and info box). TV6's direct cut at 159.04/day agrees: Full 59.4% user-days vs R1 66.3% |
| C6 | 6,470,013 vs 6,384,239 user-hours in the spec | **Done** in `00b2cbc` |
| 3 | Budget spent on day 6 | **Explained and handled by your b5 rule:** before review, 482 of your 540 alerts at 20/day were cold-start accounts; after it, 4 |
| 1 | `feature_spec.md` §6 still proposes the proc join on `(top_dst_comp, day, hour_of_day)` | Open. TV6 joins on `(user_id, hour_bin)` with processes after that account's own logons (1:1, 6,384,239 rows); could §6 say so? |
| 2 | 34 exact duplicate rows in the 724 red team events (690 distinct) | Open, your call; TV6 keeps your count so the lines stay comparable |
| 4 | V7 `ml_palette` second colour `#0284c7` too close to Full `#2563eb` (normal-vision ΔE 10.7 < 15) | Open. Proposed `["#db2777", "#65a30d"]` (passes with Full and No-NTLM, worst ΔE 16.7) |
| 5 | ML lines have no `customdata` / tooltip | Open. `eval_if_curves.parquet` has your columns (`threshold`, `alerts_per_day_quiet`, `median_latency_hours`), so your hovertemplate works as is; the quiet-day count matters most for the ML lines |
| 6 | `requirements.txt` lacks scikit-learn (imported by `apply_exclusions.py`) and pyarrow (`pd.read_parquet`) | Open |
| 7 | pandas 3.1 `inplace` warning, `score_anomalies.py:91` | Open, harmless |

## New (13/12)

8. **Two runs of `run_features.py` are not bit-identical.** Same code, same input: `sum_new_dst_rarity` differs on
   1,305 of 6,384,239 rows in the last floating-point digit (e.g. 0.01332387620941599 vs 0.013323876209415992),
   because a parallel `SUM` of doubles adds in a different order each run. Your scores then move by up to 0.047
   (probably a z-score with a tiny MAD) and 5 curve thresholds move. Caught user-days and events are equal at
   every budget, and `eval_q6_summary.json` is byte-identical, so no reported number changes. But the parquet
   hashes change on every run, so a "did anything change?" check cannot use them. A fix that keeps the SQL ANSI:
   `ROUND(SUM(...), 9)` in `02_user_hour_features.sql` (TV6's b4 SQL does this), or sum a DECIMAL.
9. **`review_evidence.py` path layout.** It reads `out.parent/clean/auth` and `out.parent/curated/dim_host.parquet`.
   The team layout (README, TV3) is `<out>/clean` and `<out>/curated`, and `run_features.py` /
   `export_manual_review.py` already look in both places. With the README layout the script cannot find the
   clean layer; TV6 ran it through a folder of symlinks. Reusing `resolve_layer()` from `export_manual_review.py`
   would fix it.
10. **Q8 (new process after the logon) has a second definition.** `review_evidence.py` derives first-seen
    processes from raw proc (Start *and* End rows), with burn-in = "no proc rows on that host before day d".
    TV6 b2 already has the team definition (Start only, 3-day per-host warm-up, 10 min after the logon) in
    `curated/tv6/logon_proc` (`n_new_mature_10m`, one row per logon). Reading it would keep one definition across
    V4, V6 and the review, and save the proc scan.
11. **The cold-start rule costs recall at large budgets.** It down-weights 19 red team user-days on days 4-30.
    On V7 the post-review Full line drops below the grey pre-review line from about 150 alerts/day (user-days
    at 250/day: 61.1% vs 68.6%). Inside the SOC zone (10-25/day) it is a clear gain (Full 15.4% -> 28.0% at 20/day).
    It may be worth one sentence in V7's caption: the rule is tuned for the SOC zone.
12. **Review labels.** `manual_review_top50_tv4.csv` is labelled by rules over the data (48 (a), 2 (c)). The plan
    (section Soát tay, step 3) asks for two people to label the same 20 independently and measure agreement;
    `apply_exclusions.py` is ready for TV3's CSV. Until then the rule rests on one rater.

## Where TV6 plugs in (unchanged)

- V7: `threshold_selection.render(extra_curves=load_ml_curves())` with `from dashboard.ml_overlay import load_ml_curves`
  (two lines: Isolation Forest without NTLM, with and without the new-process features). Your `pick_tag` does
  not filter `extra_curves`, so the lines show on both the pre- and post-review stages.
- V3 -> V4 / V6: TV6's process tab and V6 read the `InvestigationContext` your alert queue sets. A user alert opens
  the host that account reached with the most new-process logons that hour (V4), and seeds V6's spread at the host
  the account logged on from most that hour (your `primary_src_comp` rule).
- TV6 b6 numbers next to your post-review line: `reports/tv6/evaluate_ml/report.md`.
