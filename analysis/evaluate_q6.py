#!/usr/bin/env python3
"""TV4 b6: Full Q6 evaluation suite (6 mandatory experiments + Q3 host evaluation).

Every budget B (alerts/day) is turned into a per-day threshold X_d fixed from the 7 previous
days only (analysis/alerting.py): no ranking inside the evaluated day or period.

Computes and exports:
  1. Alert budget curves (days 4..30: 175 red team user-days, 724 red team events) for:
       - full, no_ntlm, no_offhours, no_srchost
     A red team user-day is caught only if an hour at or after its first red team hour crosses X_d;
     one alerted only in earlier hours is counted apart (n_early_only) and is NOT caught.
  2. Detection latency in minutes: end of the alert hour - first red team second of that user-day
  3. Quiet-day false positives/day (days 31..58, 28 days without labelled red team)
  4. R0/R1 simple rule floors, re-measured in user-day units (from ml_check/first_seen.parquet)
  5. Q3 host-day recall curves (days 4..30: 394 red team target host-days), same rule and latency

Run once per review stage; curves of every stage share one file, keyed by run_tag:
    python analysis/evaluate_q6.py --out "$LANL_OUT"                          # pre_review
    python analysis/evaluate_q6.py --out "$LANL_OUT" --suffix _post_review    # after apply_exclusions.py

Outputs (in <LANL_OUT>/tv4/):
  - eval_q6_curves.parquet          (all run_tags)
  - eval_q3_host_curves.parquet     (all run_tags)
  - eval_q6_summary{suffix}.json    (one per run_tag)
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import duckdb
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import MIN_SCORE, causal_thresholds, first_alert_hour, hour_end_second  # noqa: E402
from analysis.feature_spec import DAY_SECONDS, EVAL_DAYS, HOUR_SECONDS, QUIET_DAYS  # noqa: E402

N_EVAL_DAYS = EVAL_DAYS[1] - EVAL_DAYS[0] + 1
N_QUIET_DAYS = QUIET_DAYS[1] - QUIET_DAYS[0] + 1

# 44 budgets from 1 to 250 alerts/day, log-spaced so the 1..30 SOC zone is dense; key budgets always included.
BUDGET_GRID = tuple(sorted(
    set(np.unique(np.round(np.geomspace(1, 250, 50))).astype(int).tolist()) | {10, 15, 20, 25, 50, 100, 150, 200}
))
KEY_BUDGETS = (10, 20, 50, 100)
USER_METHODS = (
    ("full", "score_full"),
    ("no_ntlm", "score_no_ntlm"),
    ("no_offhours", "score_no_offhours"),
    ("no_srchost", "score_no_srchost"),
)
HOST_METHODS = (("host_q3_full", "score_host_q3"), ("host_q3_no_ntlm", "score_host_q3_no_ntlm"))


def load_redteam(out_dir: Path) -> pd.DataFrame:
    """Red team ground truth (all days) with hour_of_day; joined only at evaluation time."""
    rt_glob = str(out_dir / "redteam" / "day=*" / "*.parquet").replace("\\", "/")
    con = duckdb.connect()
    rt = con.execute(
        f"""
        SELECT
            CAST(time AS BIGINT) AS time,
            "user" AS user_id,
            src_comp,
            dst_comp,
            CAST(day AS INTEGER) AS day,
            CAST(FLOOR(((CAST(time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) AS hour_of_day
        FROM read_parquet('{rt_glob}', hive_partitioning = true)
        """
    ).df()
    con.close()
    return rt


def rule_floor_user_day(new_edges: pd.DataFrame, rt_eval: pd.DataFrame) -> dict[str, dict[str, float]]:
    """Re-measure R0/R1 in TV4's unit: one alert per (user, day) with >= 1 flagged new edge.

    new_edges: one row per new (user, dst host) edge with columns user_id, day (first day), at0 (first auth type).
    m3.json reports R0/R1 per edge as a daily MEDIAN; TV4 curves are daily MEANS per user-day, so both are
    recomputed here as means to compare like with like.
    """
    rt_ud = rt_eval.groupby(["user_id", "day"]).size().rename("rt_events").reset_index()
    n_ud, n_ev = len(rt_ud), int(rt_ud["rt_events"].sum())
    out: dict[str, dict[str, float]] = {}
    for name, label, edges in (
        ("R0", "every new edge", new_edges),
        ("R1", "new edge whose first logon used NTLM", new_edges[new_edges["at0"] == "NTLM"]),
    ):
        flagged = edges[["user_id", "day"]].drop_duplicates()
        in_eval = flagged["day"].between(*EVAL_DAYS)
        in_quiet = flagged["day"].between(*QUIET_DAYS)
        hit = rt_ud.merge(flagged, on=["user_id", "day"], how="inner")
        out[name] = {
            "label": label,
            "unit": "user-day",
            "alerts_per_day_eval": round(float(in_eval.sum()) / N_EVAL_DAYS, 2),
            "alerts_per_day_quiet": round(float(in_quiet.sum()) / N_QUIET_DAYS, 2),
            "edges_per_day_eval_mean": round(float(edges["day"].between(*EVAL_DAYS).sum()) / N_EVAL_DAYS, 2),
            "recall_user_day": round(len(hit) / n_ud, 4) if n_ud else float("nan"),
            "recall_event": round(float(hit["rt_events"].sum()) / n_ev, 4) if n_ev else float("nan"),
        }
    return out


def load_new_edges(out_dir: Path) -> pd.DataFrame | None:
    p = out_dir / "ml_check" / "first_seen.parquet"
    if not p.is_file():
        return None
    con = duckdb.connect()
    df = con.execute(
        f"SELECT u AS user_id, CAST(d0 AS INTEGER) AS day, at0 FROM read_parquet('{str(p).replace(chr(92), '/')}')"
    ).df()
    con.close()
    return df


def rt_first_by(rt_eval: pd.DataFrame, key: str) -> pd.DataFrame:
    """Per (key, day): first red team second, its hour of day, and the number of red team events."""
    g = rt_eval.groupby([key, "day"], as_index=False).agg(rt_first_time=("time", "min"), rt_events=("time", "size"))
    g["rt_first_hour"] = ((g["rt_first_time"] - 1) % DAY_SECONDS) // HOUR_SECONDS
    return g


def budget_curves(
    day_df: pd.DataFrame,
    hour_df: pd.DataFrame,
    key: str,
    methods: tuple[tuple[str, str], ...],
    rt_first: pd.DataFrame,
    unit: str,
    run_tag: str,
    min_score: float = MIN_SCORE,
    alert_delay_s: int = 0,
) -> pd.DataFrame:
    """One row per (method, budget) under the causal per-day threshold X_d.

    day_df: one row per entity-day (daily max score), all days. hour_df: entity-hours with the same scores.
    threshold = median X_d over the eval days (X_d itself changes day to day).
    min_score: floor of X_d (alerting.causal_thresholds); the default suits the z-score's hour tables.
    alert_delay_s: seconds after the end of the hour until every input of the hour is known; the alert is raised then,
    so it adds to the latency. 0 suits counts over the hour; a feature that looks past the hour needs that much.
    """
    in_eval = day_df["day"].between(*EVAL_DAYS).to_numpy()
    in_quiet = day_df["day"].between(*QUIET_DAYS).to_numpy()
    eval_day_ix = list(range(EVAL_DAYS[0], EVAL_DAYS[1] + 1))
    cols = [c for _, c in methods]
    rt_hours = hour_df[[key, "day", "hour_of_day", *cols]].merge(rt_first[[key, "day", "rt_first_hour"]], on=[key, "day"])
    rt_hours = rt_hours[rt_hours["hour_of_day"] >= rt_hours["rt_first_hour"]]
    rt_day = rt_first.merge(day_df[[key, "day", *cols]], on=[key, "day"], how="left")
    n_total, n_events = len(rt_first), int(rt_first["rt_events"].sum())

    rows = []
    for method_name, col in methods:
        x_tab = causal_thresholds(day_df[["day", col]], col, BUDGET_GRID, min_score)
        for budget in BUDGET_GRID:
            x = x_tab[budget]
            alerted = day_df[col].to_numpy() >= day_df["day"].map(x).to_numpy()
            caught = first_alert_hour(rt_hours, key, col, x).merge(rt_first, on=[key, "day"])
            alert_s = hour_end_second(caught["day"], caught["alert_hour"]) + alert_delay_s
            lat_min = (alert_s - caught["rt_first_time"]) / 60.0
            rt_alerted = int((rt_day[col].to_numpy() >= rt_day["day"].map(x).to_numpy()).sum())
            q25, med, q75 = np.percentile(lat_min, [25, 50, 75]) if len(caught) else (np.nan,) * 3
            rows.append({
                "run_tag": run_tag,
                "method": method_name,
                "target_budget": int(budget),
                "threshold": float(x.reindex(eval_day_ix).median()),
                "threshold_min": float(x.reindex(eval_day_ix).min()),
                "threshold_max": float(x.reindex(eval_day_ix).max()),
                "alerts_per_day_eval": float(alerted[in_eval].sum() / N_EVAL_DAYS),
                "alerts_per_day_quiet": float(alerted[in_quiet].sum() / N_QUIET_DAYS),
                f"caught_{unit}": len(caught),
                f"total_{unit}": n_total,
                f"recall_{unit}": len(caught) / n_total if n_total else float("nan"),
                "caught_event": int(caught["rt_events"].sum()),
                "total_event": n_events,
                "recall_event": float(caught["rt_events"].sum() / n_events) if n_events else float("nan"),
                "n_early_only": rt_alerted - len(caught),
                "median_latency_min": float(med),
                "iqr_latency_min": float(q75 - q25),
            })
    return pd.DataFrame(rows)


def upsert_by_tag(path: Path, new: pd.DataFrame, run_tag: str) -> pd.DataFrame:
    """Replace this run_tag's rows in a shared curves file, keeping the other stages."""
    if path.is_file():
        old = pd.read_parquet(path)
        if "run_tag" in old.columns:
            # Keep only the current schema so renamed columns from older runs don't linger as NaN
            kept = old.loc[old["run_tag"] != run_tag].reindex(columns=new.columns)
            new = pd.concat([kept, new], ignore_index=True)
    new.to_parquet(path, index=False, compression="zstd")
    return new


def _round(v: float, nd: int) -> float | None:
    return round(float(v), nd) if pd.notna(v) else None


def main() -> None:
    ap = argparse.ArgumentParser(description="Run TV4 b6 full Q6 + Q3 evaluation suite.")
    ap.add_argument(
        "--out",
        default=os.environ.get("LANL_OUT"),
        required=os.environ.get("LANL_OUT") is None,
        help="LANL Parquet output directory (or set LANL_OUT env var)",
    )
    ap.add_argument("--suffix", default="", help="Alert file suffix, e.g. _post_review (output of apply_exclusions.py)")
    ap.add_argument("--tag", default=None, help="run_tag label (default: pre_review, or the suffix without '_')")
    args = ap.parse_args()
    run_tag = args.tag or (args.suffix.strip("_") or "pre_review")

    out_dir = Path(args.out)
    tv4_dir = out_dir / "tv4"
    ud_p = tv4_dir / f"alerts_user_day{args.suffix}.parquet"
    uh_p = tv4_dir / f"alerts_user_hour{args.suffix}.parquet"
    if not ud_p.is_file() or not uh_p.is_file():
        sys.exit(f"Missing {ud_p.name} / {uh_p.name} in {tv4_dir}")
    ud = pd.read_parquet(ud_p)
    uh = pd.read_parquet(uh_p)
    hd = pd.read_parquet(tv4_dir / "alerts_host_day.parquet")  # Q3 host alerts are not changed by b5 rules
    hh = pd.read_parquet(tv4_dir / "alerts_host_hour.parquet")

    rt = load_redteam(out_dir)
    rt_eval = rt[rt["day"].between(*EVAL_DAYS)]
    total_rt_events = int(len(rt_eval))
    total_rt_ud = int(rt_eval[["user_id", "day"]].drop_duplicates().shape[0])
    total_rt_hd = int(rt_eval[["dst_comp", "day"]].drop_duplicates().shape[0])

    # Experiments 1-5: user-day curves + latency + ablations + quiet-day FP
    curves_df = budget_curves(ud, uh, "user_id", USER_METHODS, rt_first_by(rt_eval, "user_id"), "user_day", run_tag)
    curves_p = tv4_dir / "eval_q6_curves.parquet"
    upsert_by_tag(curves_p, curves_df, run_tag)

    # Experiment 6b: Q3 host-day curves
    host_curves_df = budget_curves(hd, hh, "dst_comp", HOST_METHODS, rt_first_by(rt_eval, "dst_comp"), "host_day", run_tag)
    host_curves_p = tv4_dir / "eval_q3_host_curves.parquet"
    upsert_by_tag(host_curves_p, host_curves_df, run_tag)

    # Experiment 6a: rule floors, per edge (m3.json, daily median) and per user-day (recomputed, daily mean)
    m3_p = out_dir / "ml_check" / "m3.json"
    floor_edge = json.loads(m3_p.read_text(encoding="utf-8")).get("rules", {}) if m3_p.is_file() else {}
    new_edges = load_new_edges(out_dir)
    floor_ud = rule_floor_user_day(new_edges, rt_eval) if new_edges is not None else {}

    summary = {
        "run_tag": run_tag,
        "input_files": [ud_p.name, uh_p.name, "alerts_host_day.parquet", "alerts_host_hour.parquet"],
        "threshold_rule": "per day: (budget x n)-th highest daily-max score of the n reference days [d-7, d-1] "
                          "(warm-up days 1-3 left out; day 4 uses day 3), floored at 1.0",
        "eval_days": list(EVAL_DAYS),
        "quiet_days": list(QUIET_DAYS),
        "warmup_dropped_events": int(len(rt) - len(rt_eval)),
        "denominators": {"user_days": total_rt_ud, "events": total_rt_events, "host_days": total_rt_hd},
        "floor_rules": floor_edge,
        "floor_rules_user_day": floor_ud,
        "key_budgets": {},
        "key_budgets_q3": {},
    }
    for b in KEY_BUDGETS:
        sub = curves_df[curves_df["target_budget"] == b].set_index("method")
        summary["key_budgets"][str(b)] = {
            m: {
                "threshold_median": _round(sub.loc[m, "threshold"], 3),
                "alerts_per_day_eval": _round(sub.loc[m, "alerts_per_day_eval"], 2),
                "recall_user_day": _round(sub.loc[m, "recall_user_day"], 4),
                "recall_event": _round(sub.loc[m, "recall_event"], 4),
                "n_early_only": int(sub.loc[m, "n_early_only"]),
                "median_latency_min": _round(sub.loc[m, "median_latency_min"], 1),
                "iqr_latency_min": _round(sub.loc[m, "iqr_latency_min"], 1),
                "quiet_alerts_per_day": _round(sub.loc[m, "alerts_per_day_quiet"], 2),
            }
            for m, _ in USER_METHODS
        }
        sub_h = host_curves_df[host_curves_df["target_budget"] == b].set_index("method")
        summary["key_budgets_q3"][str(b)] = {
            m: {
                "threshold_median": _round(sub_h.loc[m, "threshold"], 3),
                "alerts_per_day_eval": _round(sub_h.loc[m, "alerts_per_day_eval"], 2),
                "recall_host_day": _round(sub_h.loc[m, "recall_host_day"], 4),
                "n_early_only": int(sub_h.loc[m, "n_early_only"]),
                "median_latency_min": _round(sub_h.loc[m, "median_latency_min"], 1),
                "quiet_alerts_per_day": _round(sub_h.loc[m, "alerts_per_day_quiet"], 2),
            }
            for m, _ in HOST_METHODS
        }

    summary_p = tv4_dir / f"eval_q6_summary{args.suffix}.json"
    summary_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(
        f"[b6] run_tag={run_tag}: wrote {curves_p.name} ({len(curves_df)} rows), "
        f"{host_curves_p.name} ({len(host_curves_df)} rows), {summary_p.name}"
    )
    print(f"\n=== TV4 b6 Q6 Summary [{run_tag}] (@20 alerts/day, SOC target zone) ===")
    for m, s in summary["key_budgets"]["20"].items():
        print(
            f"  {m:<12} | {s['alerts_per_day_eval']}/d | ud={s['recall_user_day']:.1%} | ev={s['recall_event']:.1%} "
            f"| early-only={s['n_early_only']} | median_lat={s['median_latency_min']} min (IQR {s['iqr_latency_min']}) "
            f"| quiet={s['quiet_alerts_per_day']}/d"
        )
    for m, s in summary["key_budgets_q3"]["20"].items():
        print(f"  {m:<16} | {s['alerts_per_day_eval']}/d | host-day={s['recall_host_day']:.1%} "
              f"| early-only={s['n_early_only']} | quiet={s['quiet_alerts_per_day']}/d")
    for name, s in floor_ud.items():
        print(
            f"  {name} floor ({s['label']}): {s['alerts_per_day_eval']}/d user-days "
            f"(quiet {s['alerts_per_day_quiet']}/d) | ud={s['recall_user_day']:.1%} | ev={s['recall_event']:.1%}"
        )


if __name__ == "__main__":
    main()
