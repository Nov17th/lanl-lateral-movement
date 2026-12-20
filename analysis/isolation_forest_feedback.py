#!/usr/bin/env python3
"""Isolation Forest scores trained without the logons a SOC run confirmed malicious (docs/soc-loop.md, "Feedback").

From its verdict on, a confirmed logon leaves every training window: the forest for day d is fitted on days d-7..d-1
less the user-hours that hold a logon confirmed by the time of the fit, 00:00 of day d, or 00:10 for the lists with
the new-process features, whose last hour is complete only then (analysis/evaluate_ml.PROC_WINDOW_S). The whole
user-hour leaves, as it is one row of the forest's input; its features are TV4's and are not recomputed. A user-hour
of day c sits only in the windows of days c+1..c+7, so only those fits change; every other day keeps b3's scores,
which a refit must reproduce exactly before any of them is used.

Two uses:
- the replay (dashboard/soc_replay.py), once the Isolation Forest is one of its detectors: FeedbackScorer gives the
  scores without a run's confirmed logons, and until_stable() replays and rescores until the run confirms exactly
  the logons the scores were trained without. A forest reads only verdicts given before it is fitted, and a verdict
  comes at least an hour after the hour it judges, so each round settles at least one more day.
- this script: for the automatic team's run at each of V3's budgets (V3's z-score queues are the replay's detectors
  for now), V7's Isolation Forest lists trained without that run's confirmed logons, next to b3's at the same budget.

    python -I analysis/isolation_forest_feedback.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"

Reads   <LANL_OUT>/tv4/features_user_hour.parquet, <data>/curated/tv6/logon_proc/   b3's inputs
        <data>/curated/tv6/b3/if_user_hour_seeds.parquet                               b3's scores
        <LANL_OUT>/analysis/soc/, <LANL_OUT>/tv4/alerts_*                              the replay (analysis/soc_inputs.py)
        <LANL_OUT>/redteam/                                                             labels: the evaluation only
Writes  <data>/curated/tv6/b3_feedback/eval_if_feedback.parquet   per budget, list and seed: b3's and the feedback
                                                                   scores' numbers at that budget
        reports/tv6/isolation_forest_feedback/: report.md, checks.json, manifest.json, by_budget.csv (counts only)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import evaluate_ml as em  # noqa: E402
from analysis import evaluate_q6 as ev  # noqa: E402
from analysis import isolation_forest as iforest  # noqa: E402
from analysis.feature_spec import EVAL_DAYS, QUIET_DAYS  # noqa: E402

DAY_S, HOUR_S = iforest.DAY_S, iforest.HOUR_S
KEY_COLS = ["user_id", "day", "hour_of_day", "hour_bin"]
MODELS = ("if_no_ntlm", "if_no_ntlm_proc")  # V7's two Isolation Forest lines (dashboard/ml_overlay.DEFAULT_MODELS)
B3_MANIFEST = REPO / "reports" / "tv6" / "isolation_forest" / "manifest.json"
CONFIRMED_COLS = ["time", "src_user", "src_comp", "dst_comp", "confirmed_at"]


def fit_time(model: str, day: int) -> int:
    """When the forest for `day` is fitted: the end of day-1, once its last hour is complete (10 min later with the
    proc features)."""
    return (int(day) - 1) * DAY_S + (em.PROC_WINDOW_S if model in em.PROC_MODELS else 0)


def confirmed_rows(keys: pd.DataFrame, confirmed: pd.DataFrame) -> pd.DataFrame:
    """The input rows (user-hours) that hold a confirmed logon: row, day, confirmed_at (the first verdict on any of
    its logons). keys: user_id, day, hour_bin per input row. Confirmed user-hours with no input row are left out."""
    if confirmed is None or confirmed.empty:
        return pd.DataFrame({"row": pd.Series(dtype="int64"), "day": pd.Series(dtype="int64"),
                             "confirmed_at": pd.Series(dtype="int64")})
    c = confirmed.assign(hour_bin=(confirmed["time"].astype("int64") - 1) // HOUR_S)
    c = c.groupby(["src_user", "hour_bin"], as_index=False)["confirmed_at"].min()
    k = keys.loc[keys["user_id"].isin(c["src_user"]), ["user_id", "hour_bin", "day"]].reset_index(names="row")
    m = c.merge(k, left_on=["src_user", "hour_bin"], right_on=["user_id", "hour_bin"])
    return m[["row", "day", "confirmed_at"]].astype("int64").sort_values("row", ignore_index=True)


class CausalForest:
    """b3's causal fits on given inputs: day d is scored by a forest fitted on days d-7..d-1, here less the rows a SOC
    run confirmed by the fit. X: model -> input matrix; keys: user_id, day, hour_of_day, hour_bin per row, rows in day
    order; params: n_estimators, max_samples, train_days, first_day (b3's manifest). base: (model, seed) -> scores of
    the rows of days >= first_day, as b3 wrote them; a day no confirmation touches keeps them, others are refitted.
    Each fit is kept, by model, seed, day and rows left out."""

    def __init__(self, X: dict, keys: pd.DataFrame, params: dict, threads: int = 8, base: dict | None = None):
        self.X, self.keys, self.params, self.threads = X, keys.reset_index(drop=True), params, threads
        days = self.keys["day"].to_numpy()
        self.last_day = int(days.max())
        self.day_start = {d: int(np.searchsorted(days, d, "left")) for d in range(1, self.last_day + 2)}
        self.first = self.day_start[int(params["first_day"])]
        self.base = base or {}
        self._fits: dict = {}
        self.n_fits = 0

    def window(self, day: int) -> tuple[int, int]:
        """Rows of the training window of `day`: days d-7..d-1."""
        return self.day_start[max(1, day - int(self.params["train_days"]))], self.day_start[day]

    def left_out(self, rows: pd.DataFrame, model: str) -> dict[int, tuple]:
        """day -> the rows left out of its fit: in its window and confirmed by its fit. Only days with some."""
        out = {}
        for d in range(int(self.params["first_day"]), self.last_day + 1):
            lo, hi = self.window(d)
            r = rows[(rows["row"] >= lo) & (rows["row"] < hi) & (rows["confirmed_at"] <= fit_time(model, d))]
            if len(r):
                out[d] = tuple(r["row"].tolist())
        return out

    def day_scores(self, model: str, seed: int, day: int, drop: tuple = ()) -> np.ndarray:
        """Scores of the rows of `day`, from the forest fitted on its window less `drop`, rounded to float32 as b3
        stores them, so refitted and kept days are alike."""
        key = (model, seed, day, drop)
        if key not in self._fits:
            lo, hi = self.window(day)
            X = self.X[model]
            train = X[lo:hi] if not drop else np.delete(X[lo:hi], np.asarray(drop) - lo, axis=0)
            f = iforest.forest(seed, int(self.params["n_estimators"]), int(self.params["max_samples"]), self.threads)
            f.fit(train)
            self._fits[key] = (-f.score_samples(X[self.day_start[day]:self.day_start[day + 1]])).astype(np.float32)
            self.n_fits += 1
        return self._fits[key]

    def scores(self, model: str, seed: int, rows: pd.DataFrame | None = None) -> np.ndarray:
        """Scores of every row of days >= first_day, the days the rows touch refitted without them."""
        drops = self.left_out(rows, model) if rows is not None and len(rows) else {}
        base = self.base.get((model, seed))
        out = np.empty(len(self.keys) - self.first) if base is None else np.array(base, dtype=np.float64)
        for d in range(int(self.params["first_day"]), self.last_day + 1):
            if base is None or d in drops:
                a, b = self.day_start[d] - self.first, self.day_start[d + 1] - self.first
                out[a:b] = self.day_scores(model, seed, d, drops.get(d, ()))
        return out


def load_inputs(lanl: Path, data: Path, models=MODELS, threads: int = 8) -> tuple[dict, pd.DataFrame]:
    """b3's input matrices of these lists and the row keys, read and joined as analysis/isolation_forest.py does."""
    import duckdb

    from analysis import feature_spec as fs
    con = duckdb.connect()
    con.execute(f"SET threads={int(threads)}")
    con.execute(f"CREATE VIEW feat AS SELECT * FROM read_parquet({iforest.q(lanl / 'tv4' / 'features_user_hour.parquet')})")
    glob = data / "curated" / "tv6" / "logon_proc" / "day=*" / "*.parquet"
    con.execute(f"CREATE VIEW logon_proc AS SELECT * FROM read_parquet({iforest.q(glob)}, hive_partitioning = true)")
    iforest.create_proc_table(con)
    df = iforest.joined_frame(con, [f.name for f in fs.get_feature_defs("user_hour", "full")])
    con.close()
    specs = {m: c for m, c in iforest.model_specs(fs).items() if m in models}
    return iforest.model_matrices(df, specs, iforest.transforms(fs)), df[KEY_COLS].copy()


def load_base(data: Path, keys: pd.DataFrame, first_day: int, models=MODELS, seeds=(0, 1, 2)) -> dict:
    """(model, seed) -> b3's scores, rows as keys from first_day on; fails if b3's rows are not those rows."""
    cols = [f"score_{m}_s{s}" for m in models for s in seeds]
    b3 = pd.read_parquet(data / "curated" / "tv6" / "b3" / "if_user_hour_seeds.parquet",
                         columns=["user_id", "day", "hour_of_day", *cols])
    mine = keys.loc[keys["day"] >= first_day, ["user_id", "day", "hour_of_day"]].reset_index(drop=True)
    if len(b3) != len(mine) or not mine.equals(b3[["user_id", "day", "hour_of_day"]].astype(mine.dtypes)):
        raise RuntimeError("b3's scores are not for these input rows: rerun analysis/isolation_forest.py")
    return {(m, s): b3[f"score_{m}_s{s}"].to_numpy(np.float64) for m in models for s in seeds}


class FeedbackScorer:
    """One Isolation Forest list and seed for the SOC replay: its user-hour scores without the logons a run confirmed.

        scorer = FeedbackScorer(lanl_out, data)                # about a minute: b3's inputs and scores
        hours = scorer.hour_scores(run.confirmed)              # user_id, day, hour_of_day, score_<model>
        days = FeedbackScorer.day_max(hours)

    Each call refits only the days the confirmed logons touch (at most 7 per confirmed user-hour, under a second
    each), and keeps every fit for the next call. An alert of a list with the proc features is raised PROC_WINDOW_S
    after the end of its hour, and the scores need no floor of X_d (alerting.causal_thresholds(min_score=0))."""

    def __init__(self, lanl_out, data, model: str | None = None, seed: int | None = None, threads: int = 8):
        params = json.loads(B3_MANIFEST.read_text())["params"]
        self.model = model or params["main_model"]
        self.seed = params["main_seed"] if seed is None else int(seed)
        X, keys = load_inputs(Path(lanl_out), Path(data), (self.model,), threads)
        base = load_base(Path(data), keys, int(params["first_day"]), (self.model,), (self.seed,))
        self.forest = CausalForest(X, keys, params, threads, base)
        d = min(9, self.forest.last_day)   # b3's own determinism check day: a refit must give b3's scores
        a, b = self.forest.day_start[d] - self.forest.first, self.forest.day_start[d + 1] - self.forest.first
        if not np.array_equal(self.forest.day_scores(self.model, self.seed, d), base[(self.model, self.seed)][a:b]):
            raise RuntimeError(f"a refit of day {d} does not give b3's scores: rerun analysis/isolation_forest.py")
        self.keys = keys.loc[keys["day"] >= int(params["first_day"]), ["user_id", "day", "hour_of_day"]]

    def hour_scores(self, confirmed: pd.DataFrame | None) -> pd.DataFrame:
        rows = confirmed_rows(self.forest.keys, confirmed)
        return self.keys.assign(**{f"score_{self.model}": self.forest.scores(self.model, self.seed, rows)})

    @staticmethod
    def day_max(hours: pd.DataFrame) -> pd.DataFrame:
        cols = [c for c in hours.columns if c.startswith("score_")]
        return hours.groupby(["user_id", "day"], as_index=False, sort=False)[cols].max()


def same_confirmed(a: pd.DataFrame | None, b: pd.DataFrame | None) -> bool:
    """The same logons confirmed at the same times."""
    def keyset(x):
        return set() if x is None or x.empty else set(map(tuple, x[CONFIRMED_COLS].astype(str).to_numpy()))
    return keyset(a) == keyset(b)


def until_stable(replay_with, scorer: FeedbackScorer, max_rounds: int = 60):
    """Replay with the scores trained without the logons the previous replay confirmed, until a replay confirms
    exactly those (a fixed point). replay_with(hours) -> soc_state.SocRun, the replay with these Isolation Forest
    user-hour scores among its detectors. Returns (run, hours, rounds). Each round settles at least one more day (see
    the module's docstring), so it ends within a round per scored day; it fails past max_rounds."""
    confirmed = None
    for k in range(1, max_rounds + 1):
        hours = scorer.hour_scores(confirmed)
        run = replay_with(hours)
        if same_confirmed(run.confirmed, confirmed):
            return run, hours, k
        confirmed = run.confirmed
    raise RuntimeError(f"the confirmed logons still change after {max_rounds} rounds")


# ---- the script: the automatic team at each of V3's budgets --------------------------------------------------------

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def curves(day_df: pd.DataFrame, hour_df: pd.DataFrame, cols: dict, rt_first: pd.DataFrame, tag: str) -> pd.DataFrame:
    """The lists' numbers at every budget of the grid, as V7 reads them (evaluate_ml.if_curves: no floor, the proc
    lists 10 min after the hour), one block per seed. cols: (model, seed) -> score column."""
    return pd.concat([em.if_curves(day_df, hour_df, ((m, c),), rt_first, tag).assign(seed=s)
                      for (m, s), c in cols.items()], ignore_index=True)


def write_report(path: Path, manifest: dict, checks: list, by_budget: pd.DataFrame, numbers: pd.DataFrame) -> None:
    pct = ".1%"
    s0 = numbers[numbers["seed"] == manifest["params"]["main_seed"]]
    rng = (numbers.groupby(["budget", "method", "variant"])
           .agg(ud_lo=("recall_user_day", "min"), ud_hi=("recall_user_day", "max"),
                ev_lo=("recall_event", "min"), ev_hi=("recall_event", "max")).reset_index())
    t = s0.merge(rng, on=["budget", "method", "variant"])
    t = t.pivot_table(index=["budget", "method"], columns="variant",
                      values=["alerts_per_day_eval", "recall_user_day", "recall_event", "ud_lo", "ud_hi", "ev_lo",
                              "ev_hi", "median_latency_min"], aggfunc="first")
    lines = [
        "# Isolation Forest trained without the logons the SOC confirmed", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s). Do not edit by "
        "hand; rerun the script. Method: `docs/tv6-iteration-log.md` §16; the loop: `docs/soc-loop.md`.", "",
        "For each of V3's budgets, the automatic team's run (V3's z-score queues as detectors, the policy's defaults) "
        "confirms some logons. The forest of day d is fitted on days d-7..d-1 less the user-hours holding a logon "
        "confirmed by the fit (00:00 of day d, 00:10 with the proc features); the days no confirmation touches keep "
        "b3's scores. Each list is then read at the run's own budget, as V7 reads it (X_d from days d-7..d-1, no "
        "floor, the proc list's alerts 10 min after the hour).", "",
        "Dropping a few rows from a window of ~850,000 also changes which rows each tree samples (256 a tree), so a "
        "difference has to be read against the range over the three seeds.", "",
        "## Checks", "", em.md_table(pd.DataFrame(checks), em.CHECK_COLUMNS), "",
        "## What each run confirmed and what was refitted", "",
        em.md_table(by_budget, {"budget": "Budget/day", "confirmed_logons": "Confirmed logons",
                                "confirmed_user_hours": "Their user-hours", "in_inputs": "Of which input rows",
                                "first_verdict": "First verdict", "refit_days": "Days refitted (per list)",
                                "rows_left_out": "Rows left out, all fits (per list)",
                                "mean_abs_change": "Mean |score change|, refitted days",
                                "mean_abs_seed_gap": "Mean |seed 0 - seed 1|, same rows"},
                    {"mean_abs_change": ".5f", "mean_abs_seed_gap": ".5f"}), "",
        "## The lists at the run's budget (main seed; range over 3 seeds in brackets)", "",
        "| Budget/day | List | Alerts/day, days 4-30 (b3 → feedback) | User-days: b3 | User-days: feedback | "
        "Events: b3 | Events: feedback | Median latency (min) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for (b, m), r in t.iterrows():
        def cell(metric, lo, hi, v):
            return f"{r[(metric, v)]:{pct}} ({r[(lo, v)]:{pct}}-{r[(hi, v)]:{pct}})"
        lines.append(f"| {b} | {em.LABELS[m]} | {r[('alerts_per_day_eval', 'b3')]:.1f} → "
                     f"{r[('alerts_per_day_eval', 'feedback')]:.1f} | {cell('recall_user_day', 'ud_lo', 'ud_hi', 'b3')} | "
                     f"{cell('recall_user_day', 'ud_lo', 'ud_hi', 'feedback')} | "
                     f"{cell('recall_event', 'ev_lo', 'ev_hi', 'b3')} | {cell('recall_event', 'ev_lo', 'ev_hi', 'feedback')} | "
                     f"{r[('median_latency_min', 'b3')]:.0f} → {r[('median_latency_min', 'feedback')]:.0f} |")
    lines += ["", "Numbers per seed: `<data>/curated/tv6/b3_feedback/eval_if_feedback.parquet`; counts per budget: "
              "`by_budget.csv` next to this report."]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lanl-out", default=os.environ.get("LANL_OUT"))
    ap.add_argument("--data", required=True)
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "isolation_forest_feedback"))
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")
    from dashboard import soc_replay as sr

    t_start = time.time()
    lanl, data, rep = Path(args.lanl_out), Path(args.data), Path(args.reports)
    if sr.missing_inputs(lanl):
        sys.exit("the replay's inputs are missing: run analysis/soc_inputs.py --out $LANL_OUT first")
    params = json.loads(B3_MANIFEST.read_text())["params"]
    seeds, main_seed, first_day = list(params["seeds"]), int(params["main_seed"]), int(params["first_day"])
    checks: list[dict] = []

    def check(cid, name, ok, value, expect, warn=False):
        status = "PASS" if ok else ("WARN" if warn else "FAIL")
        checks.append({"id": cid, "check": name, "status": status, "value": value, "expect": expect})
        print(f"{cid} {status}: {name}: {value} (expect {expect})")

    X, keys = load_inputs(lanl, data, MODELS, args.threads)
    base = load_base(data, keys, first_day, MODELS, seeds)
    forest = CausalForest(X, keys, params, args.threads, base)
    print(f"inputs: {len(keys):,} rows ({time.time() - t_start:.0f}s)")

    runs = {b: sr.run_for(lanl, (((0, b),), None)) for b in sr.BUDGETS}
    rows = {b: confirmed_rows(keys, r.confirmed) for b, r in runs.items()}
    drops = {(b, m): forest.left_out(rows[b], m) for b in sr.BUDGETS for m in MODELS}

    # F1: a refit of every day refitted here, with nothing left out, gives b3's scores exactly
    days_all = sorted({d for dr in drops.values() for d in dr})
    worst = 0.0
    for m in MODELS:
        for s in seeds:
            for d in days_all:
                a, z = forest.day_start[d] - forest.first, forest.day_start[d + 1] - forest.first
                worst = max(worst, float(np.abs(forest.day_scores(m, s, d) - base[(m, s)][a:z]).max()))
    check("F1", "a refit with nothing left out gives b3's scores (every refitted day, list and seed)", worst == 0.0,
          f"{len(days_all)} days x {len(MODELS)} lists x {len(seeds)} seeds, max abs diff {worst:.1e}", "0")

    # F2: confirmed user-hours found among the input rows
    n_uh = {b: int(r.confirmed.assign(hb=(r.confirmed["time"] - 1) // HOUR_S)[["src_user", "hb"]]
                   .drop_duplicates().shape[0]) for b, r in runs.items()}
    found = {b: len(rows[b]) for b in sr.BUDGETS}
    check("F2", "every confirmed user-hour is an input row", all(found[b] == n_uh[b] for b in sr.BUDGETS),
          ", ".join(f"{b}: {found[b]}/{n_uh[b]}" for b in sr.BUDGETS), "all", warn=True)

    # F3: causal: a row leaves a fit only if confirmed by the fit and inside its window
    bad = 0
    for (b, m), dr in drops.items():
        conf = dict(zip(rows[b]["row"], rows[b]["confirmed_at"]))
        for d, left in dr.items():
            lo, hi = forest.window(d)
            bad += sum(1 for r in left if not (lo <= r < hi and conf[r] <= fit_time(m, d)))
    check("F3", "every row left out was confirmed by the fit and lies in its 7-day window", bad == 0, bad, 0)

    # F4: only labels the replay reads; the inputs hold none
    leaked = sorted(c for c in keys.columns if any(w in c.lower() for w in iforest.LABEL_WORDS))
    check("F4", "no label column among the forest's inputs", not leaked, leaked or "none", "none")

    rt = ev.load_redteam(lanl)
    rt_first = ev.rt_first_by(rt[rt["day"].between(*EVAL_DAYS)], "user_id")
    hour_keys = keys.loc[keys["day"] >= first_day, ["user_id", "day", "hour_of_day"]].reset_index(drop=True)
    cols = {(m, s): f"score_{m}_s{s}" for m in MODELS for s in seeds}
    base_hours = hour_keys.assign(**{c: base[k] for k, c in cols.items()})
    base_days = FeedbackScorer.day_max(base_hours)

    # F5: b3's curves recomputed here equal the stored ones (V7's lines)
    stored = pd.read_parquet(data / "curated" / "tv6" / "b6" / "eval_if_curves.parquet")
    mine = em.if_curves(base_days, base_hours, tuple((m, cols[(m, main_seed)]) for m in MODELS), rt_first, "tv6_if")
    j = mine.merge(stored, on=["method", "target_budget"], suffixes=("", "_ref"))
    diff = max(em.max_abs_diff(j[c], j[c + "_ref"]) for c in em.CURVE_COLS) if len(j) else float("inf")
    check("F5", "b3's curves recomputed here equal eval_if_curves.parquet (V7's lines)",
          len(j) == len(mine) and diff == 0, f"{len(j)} rows, max abs diff {diff:.1e}", "0")

    base_curves = curves(base_days, base_hours, cols, rt_first, "b3")
    numbers, by_budget = [], []
    for b in sr.BUDGETS:
        fb = {k: forest.scores(k[0], k[1], rows[b]) for k in cols}
        fb_hours = hour_keys.assign(**{c: fb[k] for k, c in cols.items()})
        changed = np.zeros(len(hour_keys), dtype=bool)
        for d in drops[(b, "if_no_ntlm_proc")]:
            changed[forest.day_start[d] - forest.first:forest.day_start[d + 1] - forest.first] = True
        k0, k1 = ("if_no_ntlm_proc", main_seed), ("if_no_ntlm_proc", seeds[1])
        fb_curves = curves(FeedbackScorer.day_max(fb_hours), fb_hours, cols, rt_first, "feedback")
        for variant, cv in (("b3", base_curves), ("feedback", fb_curves)):
            numbers.append(cv[cv["target_budget"] == b].assign(variant=variant, budget=b))
        c = runs[b].confirmed
        by_budget.append({
            "budget": b, "confirmed_logons": len(c), "confirmed_user_hours": n_uh[b], "in_inputs": found[b],
            "first_verdict": "" if c.empty else _moment(int(c["confirmed_at"].min())),
            "refit_days": " / ".join(f"{len(drops[(b, m)])}" for m in MODELS),
            "rows_left_out": " / ".join(f"{sum(len(v) for v in drops[(b, m)].values())}" for m in MODELS),
            "mean_abs_change": float(np.abs(fb[k0] - base[k0])[changed].mean()) if changed.any() else 0.0,
            "mean_abs_seed_gap": float(np.abs(base[k1] - base[k0])[changed].mean()) if changed.any() else 0.0,
        })
        print(f"budget {b}: {len(c)} confirmed, refitted days {by_budget[-1]['refit_days']} "
              f"({time.time() - t_start:.0f}s, {forest.n_fits} fits so far)")
    numbers = pd.concat(numbers, ignore_index=True)
    by_budget = pd.DataFrame(by_budget)

    failed = [c for c in checks if c["status"] == "FAIL"]
    if failed:
        print(f"{len(failed)} check(s) FAILED; outputs not written")
        return 1
    out_dir = data / "curated" / "tv6" / "b3_feedback"
    out_dir.mkdir(parents=True, exist_ok=True)
    keep = ["budget", "variant", "method", "seed", "target_budget", "threshold", "alerts_per_day_eval",
            "alerts_per_day_quiet", "caught_user_day", "total_user_day", "recall_user_day", "caught_event",
            "total_event", "recall_event", "n_early_only", "median_latency_min", "iqr_latency_min"]
    tmp = out_dir / "eval_if_feedback.parquet.tmp"
    numbers[keep].to_parquet(tmp, index=False, compression="zstd")
    shutil.move(tmp, out_dir / "eval_if_feedback.parquet")
    rep.mkdir(parents=True, exist_ok=True)
    by_budget.to_csv(rep / "by_budget.csv", index=False)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))
    try:
        commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    import sklearn
    manifest = {
        "script": "analysis/isolation_forest_feedback.py",
        "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__,
                     "scikit-learn": sklearn.__version__},
        "code_commit": commit,
        "params": {**params, "models": list(MODELS), "budgets": list(sr.BUDGETS), "proc_window_s": em.PROC_WINDOW_S,
                   "replay": "automatic team, soc_replay.Policy() defaults, budget from day 0"},
        "inputs": {"b3_manifest_sha256": sha256(B3_MANIFEST),
                   "soc_replay_sha256": sha256(REPO / "dashboard" / "soc_replay.py"),
                   "soc_inputs": {n: sha256(lanl / sr.SOC_DIR / n) for n in sr.INPUT_FILES}},
        "fits": forest.n_fits,
        "outputs": {"eval_if_feedback.parquet": {"rows": len(numbers),
                                                 "sha256": sha256(out_dir / "eval_if_feedback.parquet")}},
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))
    write_report(rep / "report.md", manifest, checks, by_budget, numbers)
    print(f"done: {forest.n_fits} fits, {time.time() - t_start:.0f}s")
    return 0


def _moment(t: int) -> str:
    from dashboard.clock import moment
    return moment(t)


if __name__ == "__main__":
    sys.exit(main())
