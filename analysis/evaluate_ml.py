#!/usr/bin/env python3
"""Compare the Isolation Forest with the z-score (analysis/score_anomalies.py): red team caught vs alerts per day.

Both scores go through the team's evaluation code (analysis/evaluate_q6.py, analysis/alerting.py): one budget grid,
one causal threshold X_d per day taken from days d-7..d-1 only, one catch rule (an hour at or after the first red team
hour of the user-day crosses X_d) and one set of red team denominators. Labels are joined here, after scoring.
The z-score keeps the floor alerting.MIN_SCORE, where its hour tables stop; the IF passes min_score=0 (no floor),
because its hour table keeps every hour. An IF list with the new-process features raises its alert 10 minutes after
the end of the hour (PROC_WINDOW_S), when the process window of the hour's last logon has ended; its latency counts
from then.

    python -I analysis/evaluate_ml.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"

Reads   <data>/curated/tv6/b3/*.parquet (analysis/isolation_forest.py)
        <LANL_OUT>/tv4/alerts_user_{day,hour}[_post_review].parquet, eval_q6_curves.parquet, eval_q6_summary.json
Writes  <data>/curated/tv6/b6/eval_if_curves.parquet (same columns as eval_q6_curves; extra lines for V7)
        reports/tv6/evaluate_ml/: report.md, checks.json, manifest.json and one CSV per table
"""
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

from analysis import evaluate_q6 as ev  # noqa: E402
from analysis.alerting import MIN_SCORE, causal_thresholds, first_alert_hour  # noqa: E402
from analysis.feature_spec import EVAL_DAYS, QUIET_DAYS  # noqa: E402
from analysis.score_anomalies import attach_redteam_labels  # noqa: E402

ATTACKER = "C17693"
IF_MIN_SCORE = 0.0  # floor of the IF's X_d: none, its hour table keeps every hour (scores are in (0, 1])
IF_MODELS = (
    ("if_no_ntlm", "score_if_no_ntlm"),
    ("if_no_ntlm_proc", "score_if_no_ntlm_proc"),
    ("if_full", "score_if_full"),
    ("if_full_proc", "score_if_full_proc"),
    ("if_no_ntlm_no_srchost", "score_if_no_ntlm_no_srchost"),
    ("if_no_ntlm_no_srchost_proc", "score_if_no_ntlm_no_srchost_proc"),
)
# The proc features of an hour count new processes up to 10 min after each logon (pipeline/run_logon_proc.py
# --window), so they are complete only PROC_WINDOW_S after the hour ends: these lists raise their alert then.
PROC_WINDOW_S = 600
PROC_MODELS = frozenset(m for m, _ in IF_MODELS if m.endswith("_proc"))
ZS_METHODS = (("full", "score_full"), ("no_ntlm", "score_no_ntlm"))
LABELS = {
    "if_no_ntlm": "Isolation Forest (no NTLM)",
    "if_no_ntlm_proc": "Isolation Forest + new processes (no NTLM)",
    "if_full": "Isolation Forest (full)",
    "if_full_proc": "Isolation Forest + new processes (full)",
    "if_no_ntlm_no_srchost": "Isolation Forest (no NTLM, no source-host)",
    "if_no_ntlm_no_srchost_proc": "Isolation Forest + new processes (no NTLM, no source-host)",
    "full": "Z-score full (pre-review)",
    "no_ntlm": "Z-score no-NTLM (pre-review)",
    "full_post": "Z-score full (post-review, V7 main)",
    "no_ntlm_post": "Z-score no-NTLM (post-review, V7 main)",
}
# (z-score list, IF list) compared like for like
PAIRS = (("no_ntlm", "if_no_ntlm_proc"), ("full", "if_full_proc"), ("no_ntlm", "if_no_ntlm"), ("full", "if_full"))
POST_PAIRS = (("no_ntlm_post", "if_no_ntlm_proc"), ("full_post", "if_full_proc"),
              ("no_ntlm_post", "if_no_ntlm"), ("full_post", "if_full"))
PROC_PAIRS = (("if_no_ntlm", "if_no_ntlm_proc"), ("if_full", "if_full_proc"),
              ("if_no_ntlm_no_srchost", "if_no_ntlm_no_srchost_proc"))
CONC_BUDGET = 20  # alerts/day for the diagnostics (middle of the SOC zone 10-25/day)
CURVE_COLS = ("threshold", "threshold_min", "threshold_max", "alerts_per_day_eval", "alerts_per_day_quiet",
              "recall_user_day", "recall_event", "n_early_only", "median_latency_min", "iqr_latency_min")
PCT = ".1%"
CHECK_COLUMNS = {"id": "ID", "check": "Check", "status": "Status", "value": "Value", "expect": "Expected"}
RECALL_COLUMNS = {"method": "Method", "target_budget": "Budget/day", "alerts_per_day_eval": "Days 4-30, alerts/day",
                  "recall_user_day": "User-days", "ud_seeds": "User-days, 3 seeds", "recall_event": "Events",
                  "ev_seeds": "Events, 3 seeds", "n_early_only": "Alerted only before the attack",
                  "alerts_per_day_quiet": "Quiet days, alerts/day", "median_latency_min": "Median latency (min)"}
FLOOR_RULE_COLUMNS = {"floor": "Floor", "floor_label": "Rule", "floor_alerts_per_day": "Alerts/day",
                      "floor_recall_ud": "User-days", "floor_recall_ev": "Events", "floor_quiet_per_day": "Quiet days, alerts/day"}
FLOOR_COLUMNS = {"floor": "Floor", "method": "List at the same budget", "alerts_per_day_eval": "Days 4-30, alerts/day",
                 "recall_ud": "User-days", "recall_ev": "Events", "quiet_per_day": "Quiet days, alerts/day"}
GAIN_COLUMNS = {"without": "Without proc", "with": "With proc", "budget": "Budget/day",
                "recall_ev_without": "Events without", "recall_ev_with": "Events with",
                "recall_ud_without": "User-days without", "recall_ud_with": "User-days with",
                "rt_ud_gained": "RT user-days gained", "rt_ud_lost": "RT user-days lost",
                "quiet_per_day_without": "Quiet alerts/day without", "quiet_per_day_with": "Quiet alerts/day with"}
COMPARE_COLUMNS = {"zscore_method": "Z-score list", "if_model": "IF list", "budget": "Budget/day",
                   "rt_ud_both": "RT user-days in both", "rt_ud_only_zscore": "Only z-score", "rt_ud_only_if": "Only IF",
                   "extra_alerts_per_day_eval": "Extra alerts/day (days 4-30)",
                   "extra_unlabelled_from_attacker_per_day": "of which unlabelled from C17693",
                   "union_alerts_per_day_eval": "Both lists, alerts/day", "union_recall_ud": "Both lists, user-days",
                   "union_recall_ev": "Both lists, events"}
CONC_COLUMNS = {"method": "Method", "busiest_day": "Busiest day", "alerts_on_busiest_day": "Alerts that day",
                "share_of_eval_alerts_on_busiest_day": "Share of days 4-30", "days_without_alerts_4_30": "Days 4-30 with no alert",
                "median_alerts_per_day_4_30": "Median alerts/day, days 4-30", "mean_alerts_per_day_31_58": "Mean alerts/day, days 31-58"}
COLD_COLUMNS = {"method": "List", "alerts_eval": "Alerts on days 4-30", "cold_start_alerts": "Cold-start alerts",
                "cold_start_share": "Share", "cold_start_red_team_user_days": "Of which red team user-days"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def code_commit(src: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def md_table(df: pd.DataFrame, columns: dict[str, str], formats: dict[str, str] | None = None) -> str:
    """Markdown table of `columns` ({name: header}); `formats` = {name: format spec}, NaN shown as n/a."""
    cells = df[list(columns)].copy()
    for c, spec in (formats or {}).items():
        cells[c] = ["n/a" if pd.isna(v) else format(v, spec) for v in cells[c]]
    rows = ["| " + " | ".join(map(str, r)) + " |" for r in cells.itertuples(index=False)]
    return "\n".join(["| " + " | ".join(columns.values()) + " |", "|" + "---|" * len(columns), *rows])


def labelled(df: pd.DataFrame, *cols: str) -> pd.DataFrame:
    return df.assign(**{c: df[c].map(LABELS) for c in cols})


def seed_span(df: pd.DataFrame, col: str) -> list[str]:
    return ["" if pd.isna(lo) else f"{lo:.1%}-{hi:.1%}" for lo, hi in zip(df[f"{col}_min"], df[f"{col}_max"])]


def max_abs_diff(a: pd.Series, b: pd.Series) -> float:
    """Largest |a - b|; equal values (both +inf too) and NaN on both sides count as 0, NaN on one side as inf."""
    x, y = a.to_numpy(dtype=np.float64), b.to_numpy(dtype=np.float64)
    nan_x, nan_y = np.isnan(x), np.isnan(y)
    with np.errstate(invalid="ignore"):
        d = np.where((x == y) | (nan_x & nan_y), 0.0, np.abs(x - y))
    d = np.where(nan_x ^ nan_y, np.inf, d)
    return float(d.max()) if len(d) else 0.0


def if_curves(day_df: pd.DataFrame, hour_df: pd.DataFrame, models, rt_first: pd.DataFrame, run_tag: str) -> pd.DataFrame:
    """ev.budget_curves for IF lists, one at a time: no floor, and a list in PROC_MODELS raises its alert
    PROC_WINDOW_S after the end of the hour."""
    return pd.concat([ev.budget_curves(day_df, hour_df, "user_id", ((m, c),), rt_first, "user_day", run_tag,
                                       min_score=IF_MIN_SCORE, alert_delay_s=PROC_WINDOW_S if m in PROC_MODELS else 0)
                      for m, c in models], ignore_index=True)


def keyset(df: pd.DataFrame) -> set[tuple[str, int]]:
    return set(zip(df["user_id"].astype(str), df["day"].astype(int)))


def in_days(keys: set[tuple[str, int]], days: tuple[int, int]) -> set[tuple[str, int]]:
    return {k for k in keys if days[0] <= k[1] <= days[1]}


class AlertLists:
    """Alert lists under the causal per-day threshold X_d, the rule of analysis/evaluate_q6.budget_curves.

    Each list has its own day table (daily max per user-day, every scored day, so X_d sees days d-7..d-1), the hours
    of the red team user-days from their first red team hour on, its score column and the floor of X_d.
    """

    def __init__(self, rt_first: pd.DataFrame):
        self.rt_first = rt_first  # user_id, day, rt_first_time, rt_events, rt_first_hour (days 4-30)
        self.specs: dict[str, tuple] = {}
        self._cache: dict[tuple[str, float], tuple[set, set, pd.Series]] = {}

    def add(self, name: str, day_df: pd.DataFrame, hour_df: pd.DataFrame, col: str, min_score: float) -> None:
        rt_hours = hour_df[["user_id", "day", "hour_of_day", col]].merge(
            self.rt_first[["user_id", "day", "rt_first_hour"]], on=["user_id", "day"])
        rt_hours = rt_hours[rt_hours["hour_of_day"] >= rt_hours["rt_first_hour"]]
        self.specs[name] = (day_df[["user_id", "day", col]], rt_hours, col, min_score)

    def at(self, name: str, budget: float) -> tuple[set, set, pd.Series]:
        """(alerted, caught, X_d) at `budget` alerts/day. alerted: user-days, any day, whose daily max >= X_d.
        caught: red team user-days (days 4-30) with an alert hour at or after their first red team hour."""
        key = (name, float(budget))
        if key not in self._cache:
            day_df, rt_hours, col, floor = self.specs[name]
            x = causal_thresholds(day_df[["day", col]], col, [budget], floor)[budget]
            alerted = day_df.loc[day_df[col].to_numpy() >= day_df["day"].map(x).to_numpy(), ["user_id", "day"]]
            caught = first_alert_hour(rt_hours, "user_id", col, x)
            self._cache[key] = (keyset(alerted), keyset(caught), x)
        return self._cache[key]


def write_report(path: Path, manifest: dict, checks: list, t: dict) -> None:
    """t: the result tables of main() (recall, floor, gain, compare, rho, conc, cold), rt_cov and notes."""
    d, e, q = manifest["denominators"], manifest["eval_days"], manifest["quiet_days"]
    recall = labelled(t["recall"], "method").assign(ud_seeds=seed_span(t["recall"], "recall_user_day"),
                                                    ev_seeds=seed_span(t["recall"], "recall_event"))
    floor = t["floor"]
    uses_ntlm = floor["method"].isin(["full", "full_post"]) | floor["method"].str.startswith("if_full")
    floor = labelled(floor[(floor["floor"] == "R1") == uses_ntlm], "method")    # R1 next to the NTLM lists, R0 the rest
    sections = [
        ("Checks", md_table(pd.DataFrame(checks), CHECK_COLUMNS)),
        ("Red team caught at each budget (main seed)",
         md_table(recall, RECALL_COLUMNS, {"alerts_per_day_eval": ".1f", "recall_user_day": PCT, "recall_event": PCT,
                                           "n_early_only": ".0f", "alerts_per_day_quiet": ".2f",
                                           "median_latency_min": ".0f"})),
        ("At the floor rules' own alerts/day",
         md_table(floor.drop_duplicates("floor"), FLOOR_RULE_COLUMNS,
                  {"floor_alerts_per_day": ".0f", "floor_recall_ud": PCT, "floor_recall_ev": PCT})
         + "\n\n" + md_table(floor, FLOOR_COLUMNS, {"alerts_per_day_eval": ".0f", "recall_ud": PCT, "recall_ev": PCT,
                                                    "quiet_per_day": ".1f"})),
        ("What the new-process features add (same model with and without)",
         md_table(t["gain"], GAIN_COLUMNS, {c: PCT for c in ("recall_ev_without", "recall_ev_with",
                                                             "recall_ud_without", "recall_ud_with")})),
        ("What the IF adds next to the z-score (an analyst reads both lists)",
         md_table(labelled(t["compare"], "zscore_method", "if_model"), COMPARE_COLUMNS,
                  {"union_recall_ud": PCT, "union_recall_ev": PCT})),
        ("Rank correlation of user-day scores, days 4-30 (no labels)",
         md_table(t["rho"], {"zscore": "Z-score", "if_model": "IF", "rho": "Spearman rho"})),
        (f"Diagnostic: how a {t['budget']}/day budget spreads over the days",
         md_table(labelled(t["conc"], "method"), CONC_COLUMNS,
                  {"share_of_eval_alerts_on_busiest_day": PCT, "median_alerts_per_day_4_30": ".0f"})),
    ]
    if len(t["cold"]):
        sections.append((f"Diagnostic: alerts on cold-start accounts (no remote logon in the 7 days before), {t['budget']}/day",
                         md_table(labelled(t["cold"], "method"), COLD_COLUMNS, {"cold_start_share": PCT})))
    lines = [
        "# Isolation Forest next to the z-score (V7)", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s). Do not edit by "
        "hand; rerun the script. Method: `docs/tv6-iteration-log.md`.", "",
        f"Yardstick: `analysis/evaluate_q6.py` and `analysis/alerting.py` (commit `{manifest['scoring_code']['commit'][:7]}`). "
        f"Red team caught on days {e[0]}-{e[1]} ({d['user_days']} user-days, {d['events']} events); false alerts on quiet "
        f"days {q[0]}-{q[1]}. One alert = one (account, day). Labels are incomplete, so \"false\" alerts are an upper bound.", "",
        "Threshold: a budget B (alerts/day) gives each day d its own X_d from days d-7..d-1 only. A red team user-day is "
        "caught when an hour at or after its first red team hour crosses X_d; one alerted only in earlier hours is counted "
        "apart and not caught. Days 4-30 can get more than B alerts a day: the attack days run hotter than the days before.",
        "", *t["notes"],
    ]
    for title, table in sections:
        lines += ["", f"## {title}", "", table]
    cov = t["rt_cov"]
    lines += ["", f"Proc coverage of the red team user-days: median {cov.median():.1%}; "
              f"{int((cov == 0).sum())} of {len(cov)} have none.", "",
              "Full tables: the CSV files next to this report; curves for V7: `<data>/curated/tv6/b6/eval_if_curves.parquet`."]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lanl-out", default=os.environ.get("LANL_OUT"))
    ap.add_argument("--data", required=True)
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "evaluate_ml"))
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")

    t_start = time.time()
    lanl, data = Path(args.lanl_out), Path(args.data)
    if_dir = data / "curated" / "tv6" / "b3"
    zs_dir = lanl / "tv4"
    out_dir = data / "curated" / "tv6" / "b6"
    rep = Path(args.reports)
    checks: list[dict] = []

    def check(cid: str, name: str, ok: bool, value, expect) -> None:
        checks.append({"id": cid, "check": name, "status": "PASS" if ok else "FAIL", "value": value, "expect": expect})
        print(f"{cid} {'PASS' if ok else 'FAIL'}: {name}: {value} (expect {expect})")

    if_cols = [c for _, c in IF_MODELS]
    zs_cols = [c for _, c in ZS_METHODS]
    ud = pd.read_parquet(if_dir / "if_user_day.parquet")
    uh = pd.read_parquet(if_dir / "if_user_hour.parquet", columns=["user_id", "day", "hour_of_day"] + if_cols)
    seed_hour = pd.read_parquet(if_dir / "if_user_hour_seeds.parquet")
    zs = pd.read_parquet(zs_dir / "alerts_user_day.parquet")
    zs_uh = pd.read_parquet(zs_dir / "alerts_user_hour.parquet", columns=["user_id", "day", "hour_of_day"] + zs_cols)
    zs_curves = pd.read_parquet(zs_dir / "eval_q6_curves.parquet")
    zs_summary = json.loads((zs_dir / "eval_q6_summary.json").read_text())
    post_p, post_h = zs_dir / "alerts_user_day_post_review.parquet", zs_dir / "alerts_user_hour_post_review.parquet"
    has_post = post_p.is_file() and post_h.is_file()
    zs_post = pd.read_parquet(post_p) if has_post else None
    zs_uh_post = pd.read_parquet(post_h, columns=["user_id", "day", "hour_of_day"] + zs_cols) if has_post else None

    ud, _ = attach_redteam_labels(lanl, ud, pd.DataFrame({"dst_comp": pd.Series(dtype=str),
                                                          "day": pd.Series(dtype="int64")}))
    rt = ev.load_redteam(lanl)
    rt_eval = rt[rt["day"].between(*EVAL_DAYS)]
    rt_first = ev.rt_first_by(rt_eval, "user_id")
    n_ud, n_ev = len(rt_first), int(rt_first["rt_events"].sum())
    den = zs_summary["denominators"]
    check("K1", "red team denominators equal eval_q6_summary.json (days 4-30)",
          n_ud == den["user_days"] and n_ev == den["events"],
          f"{n_ud} user-days, {n_ev} events", f"{den['user_days']} user-days, {den['events']} events")

    keys_zs = zs.loc[zs["day"] >= ud["day"].min(), ["user_id", "day"]]
    m = keys_zs.merge(ud[["user_id", "day"]], how="outer", indicator=True)["_merge"].value_counts()
    check("K2", "same user-days as alerts_user_day on the scored days",
          m.get("left_only", 0) == 0 and m.get("right_only", 0) == 0,
          f"both {m.get('both', 0):,}, only z-score {m.get('left_only', 0)}, only IF {m.get('right_only', 0)}",
          "none left over")
    rt_ud_seen = int(ud.loc[ud["day"].between(*EVAL_DAYS), "is_redteam"].sum())
    check("K3", "every red team user-day on days 4-30 has an IF score", rt_ud_seen == n_ud, rt_ud_seen, n_ud)

    # ---- curves -------------------------------------------------------------------------------------
    curves = if_curves(ud, uh, IF_MODELS, rt_first, "tv6_if")

    # harness check: the z-score curves recomputed here must equal the stored ones
    def same_as_stored(recomputed: pd.DataFrame, run_tag: str) -> tuple[pd.DataFrame, bool, str]:
        ref = zs_curves[(zs_curves["run_tag"] == run_tag) & zs_curves["method"].isin([n for n, _ in ZS_METHODS])]
        j = recomputed.merge(ref, on=["method", "target_budget"], suffixes=("", "_ref"))
        diff = max(max_abs_diff(j[c], j[c + "_ref"]) for c in CURVE_COLS) if len(j) else float("inf")
        return ref, len(j) == len(recomputed) == len(ref) and diff < 1e-12, f"{len(j)} rows, max abs diff {diff:.1e}"

    ref, ok, val = same_as_stored(ev.budget_curves(zs, zs_uh, "user_id", ZS_METHODS, rt_first, "user_day", "pre_review"),
                                  "pre_review")
    check("K4", "pre-review z-score curves recomputed here equal eval_q6_curves.parquet", ok, val, "0")
    ref_post = ref.iloc[0:0]
    if has_post:
        ref_post, ok, val = same_as_stored(ev.budget_curves(zs_post, zs_uh_post, "user_id", ZS_METHODS, rt_first,
                                                            "user_day", "post_review"), "post_review")
        check("K4b", "post-review z-score curves (V7's main line) recomputed here equal eval_q6_curves.parquet",
              ok, val, "0")

    # ---- seed sensitivity ---------------------------------------------------------------------------
    main_seed = int(json.loads((REPO / "reports" / "tv6" / "isolation_forest" / "manifest.json").read_text())["params"]["main_seed"])
    seeds = sorted({int(c.rsplit("_s", 1)[1]) for c in seed_hour.columns if c.startswith("score_")})
    seed_day = seed_hour.groupby(["user_id", "day"], as_index=False, sort=False)[
        [c for c in seed_hour.columns if c.startswith("score_")]].max()
    seed_rows = []
    for s in seeds:
        c = if_curves(seed_day, seed_hour, tuple((mdl, f"{col}_s{s}") for mdl, col in IF_MODELS), rt_first, f"seed{s}")
        c["seed"] = s
        seed_rows.append(c)
    seed_df = pd.concat(seed_rows, ignore_index=True)
    seed_key = seed_df[seed_df["target_budget"].isin(ev.KEY_BUDGETS)]
    seed_range = (seed_key.groupby(["method", "target_budget"])
                  .agg(recall_user_day_min=("recall_user_day", "min"), recall_user_day_max=("recall_user_day", "max"),
                       recall_event_min=("recall_event", "min"), recall_event_max=("recall_event", "max"),
                       quiet_min=("alerts_per_day_quiet", "min"), quiet_max=("alerts_per_day_quiet", "max"))
                  .reset_index())
    s0 = seed_df[seed_df["seed"] == main_seed].drop(columns=["seed", "run_tag"])
    j0 = s0.merge(curves, on=["method", "target_budget"], suffixes=("", "_main"))
    diff0 = max(max_abs_diff(j0[c], j0[c + "_main"]) for c in CURVE_COLS) if len(j0) else float("inf")
    check("K5", f"seed {main_seed} in the seed table reproduces the main curves", len(j0) == len(curves) and diff0 == 0,
          f"{len(j0)} rows, max abs diff {diff0:.1e}", "0")

    # ---- alert lists under X_d ----------------------------------------------------------------------
    lists = AlertLists(rt_first)
    for name, col in ZS_METHODS:
        lists.add(name, zs, zs_uh, col, MIN_SCORE)
    for name, col in IF_MODELS:
        lists.add(name, ud, uh, col, IF_MIN_SCORE)
    zs_names = [n for n, _ in ZS_METHODS]
    pairs = list(PAIRS)
    if has_post:
        same_ud = keyset(zs_post) == keyset(zs)
        check("K6", "post-review day table has the same user-days as alerts_user_day", same_ud,
              f"{len(zs_post):,} and {len(zs):,} rows", "same user-days")
        for name, col in ZS_METHODS:
            lists.add(f"{name}_post", zs_post, zs_uh_post, col, MIN_SCORE)
        zs_names += [f"{n}_post" for n, _ in ZS_METHODS]
        pairs += list(POST_PAIRS)
    all_methods = zs_names + [n for n, _ in IF_MODELS]

    # the alert delay goes to exactly the lists fed the proc features, and equals the window they were counted over
    if_inputs = json.loads((REPO / "reports" / "tv6" / "isolation_forest" / "manifest.json").read_text())["models"]
    with_proc = {m for m, _ in IF_MODELS if any(c.startswith("proc_") for c in if_inputs.get(m, []))}
    lp_window = json.loads((REPO / "reports" / "tv6" / "logon_proc" / "manifest.json").read_text())["params"]["window_s"]
    check("K7", "lists that wait PROC_WINDOW_S = lists with proc inputs (isolation_forest manifest); "
          "PROC_WINDOW_S = logon_proc window", with_proc == PROC_MODELS and lp_window == PROC_WINDOW_S,
          f"{len(PROC_MODELS)} lists wait {PROC_WINDOW_S} s; {len(with_proc)} have proc inputs; window {lp_window} s",
          "same lists, same seconds")

    n_eval_days, n_quiet_days = ev.N_EVAL_DAYS, ev.N_QUIET_DAYS
    rt_events = dict(zip(zip(rt_first["user_id"].astype(str), rt_first["day"].astype(int)), rt_first["rt_events"]))
    rt_keys = set(rt_events)

    def n_events(keys: set) -> int:
        return int(sum(rt_events.get(k, 0) for k in keys))

    zs_eval = zs[zs["day"].between(*EVAL_DAYS)]
    src_of = dict(zip(zip(zs_eval["user_id"].astype(str), zs_eval["day"].astype(int)), zs_eval["primary_src_comp"]))

    # ---- what the IF adds next to the z-score ---------------------------------------------------------
    compare = []
    for zs_m, if_m in pairs:
        for b in ev.KEY_BUDGETS:
            at, ct, _ = lists.at(zs_m, b)
            ai, ci, _ = lists.at(if_m, b)
            at_e, ai_e, at_q, ai_q = in_days(at, EVAL_DAYS), in_days(ai, EVAL_DAYS), in_days(at, QUIET_DAYS), in_days(ai, QUIET_DAYS)
            only_if = ai_e - at_e
            compare.append({
                "zscore_method": zs_m, "if_model": if_m, "budget": b,
                "zscore_recall_ud": round(len(ct) / n_ud, 4), "if_recall_ud": round(len(ci) / n_ud, 4),
                "zscore_recall_ev": round(n_events(ct) / n_ev, 4), "if_recall_ev": round(n_events(ci) / n_ev, 4),
                "rt_ud_both": len(ct & ci), "rt_ud_only_zscore": len(ct - ci), "rt_ud_only_if": len(ci - ct),
                "rt_ev_only_if": n_events(ci - ct),
                "alerts_overlap_share": round(len(at_e & ai_e) / max(1, len(ai_e)), 4),
                "extra_alerts_per_day_eval": round(len(only_if) / n_eval_days, 2),
                "extra_alerts_per_day_quiet": round(len(ai_q - at_q) / n_quiet_days, 2),
                "extra_unlabelled_from_attacker_per_day": round(
                    sum(1 for k in only_if if k not in rt_keys and src_of.get(k) == ATTACKER) / n_eval_days, 2),
                "union_alerts_per_day_eval": round(len(at_e | ai_e) / n_eval_days, 2),
                "union_recall_ud": round(len(ct | ci) / n_ud, 4),
                "union_recall_ev": round(n_events(ct | ci) / n_ev, 4),
                "union_alerts_per_day_quiet": round(len(at_q | ai_q) / n_quiet_days, 2),
            })
    compare_df = pd.DataFrame(compare)

    gain = []
    sr = seed_range.set_index(["method", "target_budget"])
    for base, plus in PROC_PAIRS:
        for b in ev.KEY_BUDGETS:
            ab, cb, _ = lists.at(base, b)
            ap_, cp, _ = lists.at(plus, b)
            rb, rp = sr.loc[(base, b)], sr.loc[(plus, b)]
            gain.append({
                "without": base, "with": plus, "budget": b,
                "recall_ud_without": round(len(cb) / n_ud, 4), "recall_ud_with": round(len(cp) / n_ud, 4),
                "recall_ev_without": round(n_events(cb) / n_ev, 4), "recall_ev_with": round(n_events(cp) / n_ev, 4),
                "rt_ud_gained": len(cp - cb), "rt_ud_lost": len(cb - cp),
                "recall_ev_without_seed_range": f"{rb['recall_event_min']:.4f}-{rb['recall_event_max']:.4f}",
                "recall_ev_with_seed_range": f"{rp['recall_event_min']:.4f}-{rp['recall_event_max']:.4f}",
                "quiet_per_day_without": round(len(in_days(ab, QUIET_DAYS)) / n_quiet_days, 2),
                "quiet_per_day_with": round(len(in_days(ap_, QUIET_DAYS)) / n_quiet_days, 2),
            })
    gain_df = pd.DataFrame(gain)

    # label-free: rank correlation of the two scores on eval user-days
    b_ev = zs_eval[["user_id", "day", *zs_cols]].merge(ud[["user_id", "day", *if_cols]], on=["user_id", "day"])
    rho = pd.DataFrame([{"zscore": t, "if_model": i, "rho": round(float(b_ev[t].rank().corr(b_ev[i].rank())), 3)}
                        for t in zs_cols for i in if_cols])

    # Diagnostic: X_d comes from the 7 days before, so a day that runs hotter than its past gets more alerts.
    conc = []
    for name in all_methods:
        alerted, _, _ = lists.at(name, CONC_BUDGET)
        per_day = (pd.Series([k[1] for k in alerted], dtype="int64").value_counts()
                   .reindex(range(EVAL_DAYS[0], QUIET_DAYS[1] + 1), fill_value=0))
        ev_days = per_day.loc[EVAL_DAYS[0]:EVAL_DAYS[1]]
        conc.append({"method": name, "budget": CONC_BUDGET, "busiest_day": int(ev_days.idxmax()),
                     "alerts_on_busiest_day": int(ev_days.max()),
                     "share_of_eval_alerts_on_busiest_day": round(float(ev_days.max()) / max(1, int(ev_days.sum())), 3),
                     "days_without_alerts_4_30": int((ev_days == 0).sum()),
                     "median_alerts_per_day_4_30": float(ev_days.median()),
                     "mean_alerts_per_day_31_58": round(float(per_day.loc[QUIET_DAYS[0]:QUIET_DAYS[1]].mean()), 2)})
    conc_df = pd.DataFrame(conc)

    # Floor rules at their own alerts/day, used as the budget. R1 needs NTLM, so the no-NTLM lists are read against R0.
    floor_rows = []
    for fname, f in zs_summary.get("floor_rules_user_day", {}).items():
        fb = float(f["alerts_per_day_eval"])
        for name in all_methods:
            alerted, caught, _ = lists.at(name, fb)
            floor_rows.append({
                "floor": fname, "floor_label": f["label"], "floor_alerts_per_day": round(fb, 2),
                "floor_recall_ud": f["recall_user_day"], "floor_recall_ev": f["recall_event"],
                "floor_quiet_per_day": f["alerts_per_day_quiet"], "method": name,
                "alerts_per_day_eval": round(len(in_days(alerted, EVAL_DAYS)) / n_eval_days, 2),
                "recall_ud": round(len(caught) / n_ud, 4), "recall_ev": round(n_events(caught) / n_ev, 4),
                "quiet_per_day": round(len(in_days(alerted, QUIET_DAYS)) / n_quiet_days, 2)})
    floor_df = pd.DataFrame(floor_rows)

    # Alerts on cold-start accounts (no remote logon in the 7 days before), as marked by the review rule.
    # Descriptive only: the IF lines are not changed.
    cold_rows = []
    if has_post:
        rule = zs_post.loc[zs_post["day"].between(*EVAL_DAYS)]
        cold = keyset(rule[rule["review_rule"].fillna("").str.contains("cold_start_account")])
        for name in all_methods:
            alerted = in_days(lists.at(name, CONC_BUDGET)[0], EVAL_DAYS)
            cold_rows.append({"method": name, "budget": CONC_BUDGET, "alerts_eval": len(alerted),
                              "cold_start_alerts": len(alerted & cold),
                              "cold_start_share": round(len(alerted & cold) / max(1, len(alerted)), 3),
                              "cold_start_red_team_user_days": len(alerted & cold & rt_keys)})
    cold_df = pd.DataFrame(cold_rows)

    # Where the IF's X_d differs in kind from the z-score's: no floor, and no score before its first scored day.
    eval_ix = range(EVAL_DAYS[0], EVAL_DAYS[1] + 1)
    x_if = pd.concat([lists.at(n, b)[2].reindex(eval_ix) for n, _ in IF_MODELS for b in ev.KEY_BUDGETS])
    x_days, x_vals = x_if.index.to_numpy(), x_if.to_numpy(dtype=np.float64)
    no_x_days = sorted({int(d) for d in x_days[np.isinf(x_vals)]})
    rt_no_x = int(rt_first["day"].isin(no_x_days).sum())
    notes = [f"The IF's X_d has no floor (min_score = {IF_MIN_SCORE:g}; the z-score keeps {MIN_SCORE:g}). Its lowest "
             f"X_d on days {EVAL_DAYS[0]}-{EVAL_DAYS[1]} at the key budgets is {x_vals[np.isfinite(x_vals)].min():.3f}.",
             f"Alert time: the end of the alert hour; for the lists with the new-process features "
             f"{PROC_WINDOW_S // 60} min later, when the process window of the hour's last logon has ended. Latency "
             "runs from the first red team second to the alert time."]
    if no_x_days:
        on = f"day {no_x_days[0]}" if len(no_x_days) == 1 else "days " + ", ".join(map(str, no_x_days))
        notes.append(f"The IF has no score before day {int(ud['day'].min())}, so it has no X_d on {on} and raises no "
                     f"alert there; {rt_no_x} of the {n_ud} red team user-days fall on {on}.")

    rt_cov = ud.loc[ud["day"].between(*EVAL_DAYS) & ud["is_redteam"], "proc_coverage"]

    failed = [c for c in checks if c["status"] == "FAIL"]
    if failed:
        print(f"{len(failed)} check(s) FAILED; outputs not written")
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "eval_if_curves.parquet.tmp"
    curves.to_parquet(tmp, index=False, compression="zstd")
    shutil.move(tmp, out_dir / "eval_if_curves.parquet")
    rep.mkdir(parents=True, exist_ok=True)
    compare_df.to_csv(rep / "compare.csv", index=False)
    gain_df.to_csv(rep / "proc_gain.csv", index=False)
    seed_range.to_csv(rep / "seed_range.csv", index=False)
    conc_df.to_csv(rep / "alert_days.csv", index=False)
    floor_df.to_csv(rep / "floor.csv", index=False)
    cold_df.to_csv(rep / "cold_start.csv", index=False)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))
    inputs = [if_dir / "if_user_day.parquet", if_dir / "if_user_hour.parquet", if_dir / "if_user_hour_seeds.parquet",
              zs_dir / "alerts_user_day.parquet", zs_dir / "alerts_user_hour.parquet", post_p, post_h,
              zs_dir / "eval_q6_curves.parquet", zs_dir / "eval_q6_summary.json"]
    manifest = {
        "script": "analysis/evaluate_ml.py", "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__},
        "scoring_code": {"commit": code_commit(REPO),
                         "evaluate_q6_sha256": sha256(REPO / "analysis" / "evaluate_q6.py"),
                         "alerting_sha256": sha256(REPO / "analysis" / "alerting.py")},
        "params": {"if_min_score": IF_MIN_SCORE, "zscore_min_score": MIN_SCORE, "diagnostic_budget": CONC_BUDGET,
                   "seeds": seeds, "main_seed": main_seed},
        "inputs": {p.name: sha256(p) for p in inputs if p.is_file()},
        "eval_days": list(EVAL_DAYS), "quiet_days": list(QUIET_DAYS),
        "denominators": {"user_days": n_ud, "events": n_ev},
        "outputs": {"eval_if_curves.parquet": {"rows": len(curves), "sha256": sha256(out_dir / "eval_if_curves.parquet")}},
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))

    zs_key = pd.concat([ref, ref_post.assign(method=ref_post["method"] + "_post")])
    recall = pd.concat([zs_key[zs_key["target_budget"].isin(ev.KEY_BUDGETS)].sort_values(["method", "target_budget"]),
                        curves[curves["target_budget"].isin(ev.KEY_BUDGETS)].merge(seed_range, on=["method", "target_budget"])],
                       ignore_index=True)
    write_report(rep / "report.md", manifest, checks,
                 {"recall": recall, "floor": floor_df, "gain": gain_df, "compare": compare_df, "rho": rho,
                  "conc": conc_df, "cold": cold_df, "rt_cov": rt_cov, "budget": CONC_BUDGET, "notes": notes})
    print(f"done in {time.time() - t_start:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
