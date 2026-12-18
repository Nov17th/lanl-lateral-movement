#!/usr/bin/env python3
"""TV4 b5 (part 2): Measure inter-rater agreement with TV3 and feed review labels back as score rules.

Supports two operations:
  1. Agreement check (--tv4-csv and --tv3-csv):
     Exact agreement on the shared 20 reviewed alerts (must be >= 16/20 per docs/review_checklist.md)
     and Cohen's Kappa, listing any disagreements for discussion.
  2. Apply review rules (--apply-rules):
     Each rule is a column condition for a pattern labelled (a) "normal but unusual". A matching alert is
     DOWN-WEIGHTED (score x weight), never removed, and conditions only look at days strictly before d
     (same causal window as the scoring), so no account is dropped and no future data is used.
     Writes alerts_user_{day,hour}_post_review.parquet and prints Before/After at the same threshold X.
     If --tv4-csv is given too, prints how the rules cover each review label (a rule should hit (a), not (c)).

Next step: python analysis/evaluate_q6.py --out "$LANL_OUT" --suffix _post_review

Usage:
    python analysis/apply_exclusions.py --tv4-csv tv4_labels.csv --tv3-csv tv3_labels.csv
    python analysis/apply_exclusions.py --out "$LANL_OUT" --apply-rules [--tv4-csv tv4_labels.csv]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import duckdb
import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import causal_thresholds  # noqa: E402
from analysis.evaluate_q6 import N_EVAL_DAYS, N_QUIET_DAYS, load_redteam  # noqa: E402
from analysis.feature_spec import EVAL_DAYS, QUIET_DAYS  # noqa: E402

SCORE_COLS = ("score_full", "score_no_ntlm", "score_no_offhours", "score_no_srchost")
HISTORY_DAYS = 7  # same window as the scoring baseline [d-7, d-1]

# Review rules: one per (a) pattern from docs/review_checklist.md. Add a rule only after the review labels show it.
# condition is ANSI SQL over the causal history columns built in add_causal_history().
REVIEW_RULES: dict[str, dict[str, object]] = {
    "cold_start_account": {
        "why": "(a) account with no remote logons in the previous 7 days: it has no baseline, so every edge "
        "counts as new. Same idea as the global warm-up (days 1-3), applied per account.",
        "condition": "h_active_days_7 = 0",
        "weight": 0.5,
    },
}


def compute_agreement(tv4_df: pd.DataFrame, tv3_df: pd.DataFrame, n_shared: int = 20) -> dict[str, object]:
    """Compute exact agreement and Cohen's Kappa on shared reviewed alerts."""
    a = tv4_df[["alert_id", "label"]].dropna().head(n_shared).rename(columns={"label": "label_tv4"})
    b = tv3_df[["alert_id", "label"]].dropna().head(n_shared).rename(columns={"label": "label_tv3"})
    merged = a.merge(b, on="alert_id", how="inner")
    if merged.empty:
        raise ValueError("No overlapping alert_id rows found between TV4 and TV3 review CSVs.")
    merged["label_tv4"] = merged["label_tv4"].astype(str).str.strip().str.lower()
    merged["label_tv3"] = merged["label_tv3"].astype(str).str.strip().str.lower()
    agree_count = int((merged["label_tv4"] == merged["label_tv3"]).sum())
    total = int(len(merged))
    kappa = float(cohen_kappa_score(merged["label_tv4"], merged["label_tv3"]))
    disagreements = merged[merged["label_tv4"] != merged["label_tv3"]]
    return {
        "total_shared": total,
        "agree_count": agree_count,
        "agreement_rate": agree_count / total,
        "cohen_kappa": kappa,
        "passes_threshold": agree_count >= 16 if total == 20 else (agree_count / total) >= 0.80,
        "disagreements": disagreements,
    }


def add_causal_history(ud: pd.DataFrame) -> pd.DataFrame:
    """Per (user, day): activity in [d-7, d-1] only. ANSI window frame, Spark-compatible."""
    con = duckdb.connect()
    con.register("ud", ud[["user_id", "day"]])
    hist = con.execute(
        f"""
        SELECT user_id, day,
               COUNT(*) OVER (PARTITION BY user_id ORDER BY day
                              RANGE BETWEEN {HISTORY_DAYS} PRECEDING AND 1 PRECEDING) AS h_active_days_{HISTORY_DAYS}
        FROM ud
        """
    ).df()
    con.close()
    return ud.merge(hist, on=["user_id", "day"], how="left")


def apply_review_rules(ud: pd.DataFrame, uh: pd.DataFrame, rule_names: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return post-review copies: matching user-days get score x weight (lowest weight wins) and review_rule."""
    if ud.duplicated(["user_id", "day"]).any():
        raise ValueError("alerts_user_day must have one row per (user_id, day)")
    post = add_causal_history(ud)
    post["review_weight"] = 1.0
    post["review_rule"] = ""
    con = duckdb.connect()
    for name in rule_names:
        rule = REVIEW_RULES[name]
        con.register("post", post)
        mask = con.execute(f"SELECT ({rule['condition']}) AS m FROM post").df()["m"].fillna(False).to_numpy()
        w = float(rule["weight"])
        post.loc[mask & (w < post["review_weight"]), "review_weight"] = w
        post.loc[mask, "review_rule"] = np.where(
            post.loc[mask, "review_rule"] == "", name, post.loc[mask, "review_rule"] + "," + name
        )
    con.close()
    for col in SCORE_COLS:
        post[col] = post[col] * post["review_weight"]

    uh_post = uh.merge(post[["user_id", "day", "review_weight"]], on=["user_id", "day"], how="left")
    uh_post["review_weight"] = uh_post["review_weight"].fillna(1.0)
    for col in SCORE_COLS:
        uh_post[col] = uh_post[col] * uh_post["review_weight"]
    return post, uh_post


def before_after(ud: pd.DataFrame, post: pd.DataFrame, rt_eval: pd.DataFrame) -> pd.DataFrame:
    """Checklist step 5 with the causal per-day threshold X_d: at the SAME X_d (pre-review) and at the same budget b.

    Quick user-day view (daily max >= X_d). The hour-exact numbers (early-only, latency) come from evaluate_q6.py.
    X = median of X_d over days 4-30.
    """
    n_ud = rt_eval[["user_id", "day"]].drop_duplicates().shape[0]
    n_ev = len(rt_eval)
    budgets = (10, 20, 50)
    pre_e, post_e = (f[f["day"].between(*EVAL_DAYS)] for f in (ud, post))
    pre_q, post_q = (f[f["day"].between(*QUIET_DAYS)] for f in (ud, post))
    rows = []
    for col in ("score_full", "score_no_ntlm"):
        x_pre = causal_thresholds(ud[["day", col]], col, budgets)
        x_post = causal_thresholds(post[["day", col]], col, budgets)
        for b in budgets:
            def over(f: pd.DataFrame, x: pd.DataFrame) -> pd.Series:
                return f[col] >= f["day"].map(x[b])
            pre_hit, post_hit_x, post_hit_b = pre_e[over(pre_e, x_pre)], post_e[over(post_e, x_pre)], post_e[over(post_e, x_post)]
            rows.append({
                "score": col,
                "budget": b,
                "X": round(float(x_pre[b].reindex(range(EVAL_DAYS[0], EVAL_DAYS[1] + 1)).median()), 2),
                "alerts/d pre": round(len(pre_hit) / N_EVAL_DAYS, 1),
                "alerts/d post@X": round(len(post_hit_x) / N_EVAL_DAYS, 1),
                "quiet/d pre": round(over(pre_q, x_pre).sum() / N_QUIET_DAYS, 2),
                "quiet/d post@X": round(over(post_q, x_pre).sum() / N_QUIET_DAYS, 2),
                "RT ud kept@X": f"{post_hit_x['is_redteam'].sum()}/{pre_hit['is_redteam'].sum()}",
                "ud pre": f"{pre_hit['is_redteam'].sum() / n_ud:.1%}",
                "ud post@b": f"{post_hit_b['is_redteam'].sum() / n_ud:.1%}",
                "ev pre": f"{pre_hit['rt_event_count'].sum() / n_ev:.1%}",
                "ev post@b": f"{post_hit_b['rt_event_count'].sum() / n_ev:.1%}",
            })
    return pd.DataFrame(rows)


def rule_coverage(labels: pd.DataFrame, post: pd.DataFrame) -> pd.DataFrame:
    """Crosstab of review label x matched rule: a good (a) rule hits (a) rows and leaves (c) rows alone.

    Rows not labelled yet show as '(unlabelled)', so the table is useful before and after the review.
    """
    lab = labels[["user_id", "day", "label"]].copy()
    lab["label"] = lab["label"].astype("string").str.strip().str.lower().fillna("(unlabelled)")
    m = lab.merge(post[["user_id", "day", "review_rule"]], on=["user_id", "day"], how="left")
    return pd.crosstab(m["label"], m["review_rule"].replace("", "(none)").fillna("(none)"))


def main() -> None:
    ap = argparse.ArgumentParser(description="TV4 b5: Inter-rater agreement check & review score rules.")
    ap.add_argument("--tv4-csv", default=None, help="TV4 labelled manual review CSV")
    ap.add_argument("--tv3-csv", default=None, help="TV3 labelled manual review CSV")
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="LANL Parquet output directory")
    ap.add_argument("--apply-rules", action="store_true", help="Apply review rules and print Before/After")
    ap.add_argument("--rules", default=",".join(REVIEW_RULES), help=f"Comma list from: {', '.join(REVIEW_RULES)}")
    args = ap.parse_args()

    if args.tv4_csv and args.tv3_csv:
        res = compute_agreement(pd.read_csv(args.tv4_csv), pd.read_csv(args.tv3_csv))
        status = "PASS (>= 16/20)" if res["passes_threshold"] else "BELOW THRESHOLD (< 16/20 — revise checklist)"
        print(
            f"[b5] Agreement: {res['agree_count']}/{res['total_shared']} ({res['agreement_rate']:.1%}), "
            f"Cohen's Kappa: {res['cohen_kappa']:.3f} -> {status}"
        )
        dis = res["disagreements"]
        if not dis.empty:
            print("Disagreements:")
            print(dis.to_string(index=False))

    if args.apply_rules:
        if not args.out:
            sys.exit("--out or LANL_OUT is required with --apply-rules")
        rule_names = [r.strip() for r in args.rules.split(",") if r.strip()]
        unknown = set(rule_names) - set(REVIEW_RULES)
        if unknown:
            sys.exit(f"Unknown rules: {sorted(unknown)}")
        out_dir = Path(args.out)
        tv4_dir = out_dir / "tv4"
        ud = pd.read_parquet(tv4_dir / "alerts_user_day.parquet")
        uh = pd.read_parquet(tv4_dir / "alerts_user_hour.parquet")
        post, uh_post = apply_review_rules(ud, uh, rule_names)

        p_ud, p_uh = tv4_dir / "alerts_user_day_post_review.parquet", tv4_dir / "alerts_user_hour_post_review.parquet"
        post.to_parquet(p_ud, index=False, compression="zstd")
        uh_post.to_parquet(p_uh, index=False, compression="zstd")

        rt = load_redteam(out_dir)
        rt_eval = rt[rt["day"].between(*EVAL_DAYS)]
        for name in rule_names:
            r = REVIEW_RULES[name]
            hit = post["review_rule"].str.contains(name)
            ev_hit = hit & post["day"].between(*EVAL_DAYS)
            print(
                f"[b5] rule {name}: {r['condition']} -> score x {r['weight']} | {hit.sum():,} user-days "
                f"({ev_hit.sum():,} on days 4-30, of which {post.loc[ev_hit, 'is_redteam'].sum()} red team)\n      {r['why']}"
            )
        print(f"[b5] Wrote {p_ud.name} and {p_uh.name} (no rows removed: {len(post):,} user-days)")
        print("\n=== Before vs After review rules (days 4-30; quiet = days 31-58) ===")
        print(before_after(ud, post, rt_eval).to_string(index=False))
        if args.tv4_csv:
            print("\n=== Rule coverage by review label ===")
            print(rule_coverage(pd.read_csv(args.tv4_csv), post).to_string())
        print("\nNext: python analysis/evaluate_q6.py --out \"$LANL_OUT\" --suffix _post_review")


if __name__ == "__main__":
    main()
