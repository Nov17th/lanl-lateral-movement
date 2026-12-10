#!/usr/bin/env python3
"""TV4 b6: Full Q6 evaluation suite (6 mandatory experiments + Q3 host evaluation).

Computes and exports:
  1. Alert budget curves (days 4..30: 175 red team user-days, 724 red team events) for:
       - full, no_ntlm, no_offhours, no_srchost
  2. Detection latency (median & IQR hours from first red team hour to first alerted hour on that day)
  3. Quiet-day false positives/day (days 31..58, 28 days without labelled red team)
  4. R0/R1 simple rule floors, re-measured in user-day units (from ml_check/first_seen.parquet)
  5. Q3 host-day recall curves (days 4..30: 394 red team target host-days)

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

from analysis.feature_spec import EVAL_DAYS, QUIET_DAYS  # noqa: E402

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


def threshold_at_budget(scores: np.ndarray, budget: float) -> float:
    """Score of the (budget * eval days)-th highest eval alert: alerts with score >= it fill the budget."""
    s_sorted = np.sort(scores)[::-1]
    k = min(len(s_sorted) - 1, int(budget * N_EVAL_DAYS) - 1)
    return float(s_sorted[k])


def compute_latency_hours(
    alerts_hour_eval: pd.DataFrame,
    rt_first_hour: pd.DataFrame,
    score_col: str,
    threshold: float,
) -> tuple[float, float]:
    """Compute median and IQR detection latency (in hours) for caught red team (user, day) pairs."""
    hit_h = alerts_hour_eval[alerts_hour_eval[score_col] >= threshold]
    if hit_h.empty:
        return float("nan"), float("nan")

    merged = rt_first_hour.merge(
        hit_h[["user_id", "day", "hour_of_day"]],
        on=["user_id", "day"],
        how="inner",
    )
    if merged.empty:
        return float("nan"), float("nan")

    # Prefer earliest alert at or after first red team hour; if alerted earlier the same day, latency = 0.0h
    same_or_after = merged[merged["hour_of_day"] >= merged["rt_first_hour"]]
    earliest_after = same_or_after.groupby(["user_id", "day"], as_index=False)["hour_of_day"].min()
    any_hit = merged.groupby(["user_id", "day"], as_index=False)["hour_of_day"].min().rename(
        columns={"hour_of_day": "any_alert_hour"}
    )
    lat = rt_first_hour.merge(any_hit, on=["user_id", "day"], how="inner").merge(
        earliest_after, on=["user_id", "day"], how="left"
    )
    lat["latency_h"] = np.where(
        lat["any_alert_hour"] <= lat["rt_first_hour"],
        0.0,
        (lat["hour_of_day"] - lat["rt_first_hour"]).astype(float),
    )
    vals = lat["latency_h"].dropna().to_numpy()
    if len(vals) == 0:
        return float("nan"), float("nan")
    q25, med, q75 = np.percentile(vals, [25, 50, 75])
    return float(med), float(q75 - q25)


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


def budget_curves(
    eval_df: pd.DataFrame,
    quiet_df: pd.DataFrame,
    methods: tuple[tuple[str, str], ...],
    hit_cols: dict[str, tuple[str, int]],
    run_tag: str,
    latency: tuple[pd.DataFrame, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """One row per (method, budget). hit_cols maps output name -> (label column to sum, denominator)."""
    rows = []
    for method_name, col in methods:
        scores = eval_df[col].to_numpy()
        for budget in BUDGET_GRID:
            thr = threshold_at_budget(scores, budget)
            hit = eval_df[eval_df[col] >= thr]
            row = {
                "run_tag": run_tag,
                "method": method_name,
                "target_budget": int(budget),
                "threshold": thr,
                "alerts_per_day_eval": float(len(hit) / N_EVAL_DAYS),
                "alerts_per_day_quiet": float((quiet_df[col] >= thr).sum() / N_QUIET_DAYS),
            }
            for name, (label_col, total) in hit_cols.items():
                caught = int(hit[label_col].sum())
                row[f"caught_{name}"] = caught
                row[f"total_{name}"] = total
                row[f"recall_{name}"] = caught / total if total else float("nan")
            if latency is not None:
                row["median_latency_hours"], row["iqr_latency_hours"] = compute_latency_hours(
                    latency[0], latency[1], col, thr
                )
            rows.append(row)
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

    rt = load_redteam(out_dir)
    rt_eval = rt[rt["day"].between(*EVAL_DAYS)]
    total_rt_events = int(len(rt_eval))
    total_rt_ud = int(rt_eval[["user_id", "day"]].drop_duplicates().shape[0])
    total_rt_hd = int(rt_eval[["dst_comp", "day"]].drop_duplicates().shape[0])
    rt_first_hour = rt_eval.groupby(["user_id", "day"], as_index=False)["hour_of_day"].min().rename(
        columns={"hour_of_day": "rt_first_hour"}
    )

    # Experiments 1-5: user-day curves + latency + ablations + quiet-day FP
    curves_df = budget_curves(
        ud[ud["day"].between(*EVAL_DAYS)],
        ud[ud["day"].between(*QUIET_DAYS)],
        USER_METHODS,
        {"user_day": ("is_redteam", total_rt_ud), "event": ("rt_event_count", total_rt_events)},
        run_tag,
        latency=(uh[uh["day"].between(*EVAL_DAYS)], rt_first_hour),
    )
    curves_p = tv4_dir / "eval_q6_curves.parquet"
    upsert_by_tag(curves_p, curves_df, run_tag)

    # Experiment 6b: Q3 host-day curves
    host_curves_df = budget_curves(
        hd[hd["day"].between(*EVAL_DAYS)],
        hd[hd["day"].between(*QUIET_DAYS)],
        HOST_METHODS,
        {"host_day": ("is_redteam_target", total_rt_hd)},
        run_tag,
    )
    host_curves_p = tv4_dir / "eval_q3_host_curves.parquet"
    upsert_by_tag(host_curves_p, host_curves_df, run_tag)

    # Experiment 6a: rule floors, per edge (m3.json, daily median) and per user-day (recomputed, daily mean)
    m3_p = out_dir / "ml_check" / "m3.json"
    floor_edge = json.loads(m3_p.read_text(encoding="utf-8")).get("rules", {}) if m3_p.is_file() else {}
    new_edges = load_new_edges(out_dir)
    floor_ud = rule_floor_user_day(new_edges, rt_eval) if new_edges is not None else {}

    summary = {
        "run_tag": run_tag,
        "input_files": [ud_p.name, uh_p.name],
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
                "threshold": _round(sub.loc[m, "threshold"], 3),
                "alerts_per_day_eval": _round(sub.loc[m, "alerts_per_day_eval"], 2),
                "recall_user_day": _round(sub.loc[m, "recall_user_day"], 4),
                "recall_event": _round(sub.loc[m, "recall_event"], 4),
                "median_latency_h": _round(sub.loc[m, "median_latency_hours"], 2),
                "iqr_latency_h": _round(sub.loc[m, "iqr_latency_hours"], 2),
                "quiet_alerts_per_day": _round(sub.loc[m, "alerts_per_day_quiet"], 2),
            }
            for m, _ in USER_METHODS
        }
        sub_h = host_curves_df[host_curves_df["target_budget"] == b].set_index("method")
        summary["key_budgets_q3"][str(b)] = {
            m: {
                "threshold": _round(sub_h.loc[m, "threshold"], 3),
                "recall_host_day": _round(sub_h.loc[m, "recall_host_day"], 4),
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
            f"  {m:<12} | ud={s['recall_user_day']:.1%} | ev={s['recall_event']:.1%} "
            f"| median_lat={s['median_latency_h']}h (IQR {s['iqr_latency_h']}h) | quiet={s['quiet_alerts_per_day']}/d"
        )
    for m, s in summary["key_budgets_q3"]["20"].items():
        print(f"  {m:<16} | host-day={s['recall_host_day']:.1%} | quiet={s['quiet_alerts_per_day']}/d")
    for name, s in floor_ud.items():
        print(
            f"  {name} floor ({s['label']}): {s['alerts_per_day_eval']}/d user-days "
            f"(quiet {s['alerts_per_day_quiet']}/d) | ud={s['recall_user_day']:.1%} | ev={s['recall_event']:.1%}"
        )


if __name__ == "__main__":
    main()
