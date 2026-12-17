#!/usr/bin/env python3
"""Compare the Isolation Forest with the z-score (analysis/score_anomalies.py): red team caught vs alerts per day.

The curves are computed with the z-score's own evaluation code (analysis/evaluate_q6.py), so both scores share
one budget grid, threshold rule and set of red team denominators. Labels are joined here, after scoring.

    python -I analysis/evaluate_ml.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" [--src <checkout>]

Reads   <data>/curated/tv6/b3/*.parquet (analysis/isolation_forest.py)
        <LANL_OUT>/tv4/alerts_user_day[_post_review].parquet, eval_q6_curves.parquet, eval_q6_summary.json
Writes  <data>/curated/tv6/b6/eval_if_curves.parquet (same columns as eval_q6_curves; extra lines for V7)
        reports/tv6/evaluate_ml/: report.md, checks.json, manifest.json and one CSV per table
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ATTACKER = "C17693"
IF_MODELS = (
    ("if_no_ntlm", "score_if_no_ntlm"),
    ("if_no_ntlm_proc", "score_if_no_ntlm_proc"),
    ("if_full", "score_if_full"),
    ("if_full_proc", "score_if_full_proc"),
    ("if_no_ntlm_no_srchost", "score_if_no_ntlm_no_srchost"),
    ("if_no_ntlm_no_srchost_proc", "score_if_no_ntlm_no_srchost_proc"),
)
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
# (z-score method, z-score column, IF model) compared like for like
PAIRS = (("no_ntlm", "score_no_ntlm", "if_no_ntlm_proc"), ("full", "score_full", "if_full_proc"),
         ("no_ntlm", "score_no_ntlm", "if_no_ntlm"), ("full", "score_full", "if_full"))
POST_PAIRS = (("no_ntlm_post", "score_no_ntlm_post", "if_no_ntlm_proc"), ("full_post", "score_full_post", "if_full_proc"),
              ("no_ntlm_post", "score_no_ntlm_post", "if_no_ntlm"), ("full_post", "score_full_post", "if_full"))
PROC_PAIRS = (("if_no_ntlm", "if_no_ntlm_proc"), ("if_full", "if_full_proc"),
              ("if_no_ntlm_no_srchost", "if_no_ntlm_no_srchost_proc"))
CONC_BUDGET = 20  # alerts/day for the diagnostics (middle of the SOC zone 10-25/day)
PCT = ".1%"
CHECK_COLUMNS = {"id": "ID", "check": "Check", "status": "Status", "value": "Value", "expect": "Expected"}
RECALL_COLUMNS = {"method": "Method", "target_budget": "Budget/day", "recall_user_day": "User-days",
                  "ud_seeds": "User-days, 3 seeds", "recall_event": "Events", "ev_seeds": "Events, 3 seeds",
                  "alerts_per_day_quiet": "Quiet days, alerts/day", "median_latency_hours": "Median latency (h)"}
FLOOR_RULE_COLUMNS = {"floor": "Floor", "floor_label": "Rule", "floor_alerts_per_day": "Alerts/day",
                      "floor_recall_ud": "User-days", "floor_recall_ev": "Events", "floor_quiet_per_day": "Quiet days, alerts/day"}
FLOOR_COLUMNS = {"floor": "Floor", "method": "List at the same alerts/day", "recall_ud": "User-days", "recall_ev": "Events",
                 "quiet_per_day": "Quiet days, alerts/day"}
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


def write_report(path: Path, manifest: dict, checks: list, t: dict) -> None:
    """t: the result tables of main() (recall, floor, gain, compare, rho, conc, perday, cold) and rt_cov."""
    d, e, q = manifest["denominators"], manifest["eval_days"], manifest["quiet_days"]
    recall = labelled(t["recall"], "method").assign(ud_seeds=seed_span(t["recall"], "recall_user_day"),
                                                    ev_seeds=seed_span(t["recall"], "recall_event"))
    floor = t["floor"]
    uses_ntlm = floor["method"].isin(["full", "full_post"]) | floor["method"].str.startswith("if_full")
    floor = labelled(floor[(floor["floor"] == "R1") == uses_ntlm], "method")    # R1 next to the NTLM lists, R0 the rest
    budgets = sorted(t["perday"]["alerts_per_day"].unique())
    perday = t["perday"].pivot(index="method", columns="alerts_per_day", values=["recall_user_day", "recall_event"])
    perday.columns = [f"{m}_{n}" for m, n in perday.columns]
    perday = labelled(perday.loc[pd.unique(t["perday"]["method"])].reset_index(), "method")
    perday_cols = {"method": "Method"} | {f"{m}_{n}": f"{n}/day, {h}" for n in budgets
                                          for m, h in (("recall_user_day", "user-days"), ("recall_event", "events"))}
    sections = [
        ("Checks", md_table(pd.DataFrame(checks), CHECK_COLUMNS)),
        ("Red team caught at each budget (main seed)",
         md_table(recall, RECALL_COLUMNS, {"recall_user_day": PCT, "recall_event": PCT, "alerts_per_day_quiet": ".2f",
                                           "median_latency_hours": ".1f"})),
        ("At the floor rules' own alerts/day",
         md_table(floor.drop_duplicates("floor"), FLOOR_RULE_COLUMNS,
                  {"floor_alerts_per_day": ".0f", "floor_recall_ud": PCT, "floor_recall_ev": PCT})
         + "\n\n" + md_table(floor, FLOOR_COLUMNS, {"recall_ud": PCT, "recall_ev": PCT, "quiet_per_day": ".1f"})),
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
        ("Diagnostic: a fixed number of alerts every day", md_table(perday, perday_cols, {c: PCT for c in perday_cols if c != "method"})),
    ]
    if len(t["cold"]):
        sections.append((f"Diagnostic: alerts on cold-start accounts (no remote logon in the 7 days before), {t['budget']}/day",
                         md_table(labelled(t["cold"], "method"), COLD_COLUMNS, {"cold_start_share": PCT})))
    lines = [
        "# Isolation Forest next to the z-score (V7)", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s). Do not edit by "
        "hand; rerun the script. Method: `docs/tv6-iteration-log.md`.", "",
        f"Yardstick: `analysis/evaluate_q6.py` (commit `{manifest['scoring_code']['commit'][:7]}`). Red team caught on days "
        f"{e[0]}-{e[1]} ({d['user_days']} user-days, {d['events']} events); false alerts on quiet days {q[0]}-{q[1]}. "
        "One alert = one (account, day). Labels are incomplete, so \"false\" alerts are an upper bound.",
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
    ap.add_argument("--src", default=str(REPO), help="checkout holding analysis/evaluate_q6.py (default: this repo)")
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "evaluate_ml"))
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")

    t_start = time.time()
    lanl, data, src = Path(args.lanl_out), Path(args.data), Path(args.src).resolve()
    if not (src / "analysis" / "evaluate_q6.py").is_file():
        sys.exit(f"analysis/evaluate_q6.py not found under {src}; pass --src <checkout that has it>")
    sys.path.insert(0, str(src))
    from analysis import evaluate_q6 as ev
    from analysis.feature_spec import EVAL_DAYS, QUIET_DAYS
    from analysis.score_anomalies import attach_redteam_labels

    if_dir = data / "curated" / "tv6" / "b3"
    zs_dir = lanl / "tv4"
    out_dir = data / "curated" / "tv6" / "b6"
    rep = Path(args.reports)
    checks: list[dict] = []

    def check(cid: str, name: str, ok: bool, value, expect) -> None:
        checks.append({"id": cid, "check": name, "status": "PASS" if ok else "FAIL", "value": value, "expect": expect})
        print(f"{cid} {'PASS' if ok else 'FAIL'}: {name}: {value} (expect {expect})")

    ud = pd.read_parquet(if_dir / "if_user_day.parquet")
    uh = pd.read_parquet(if_dir / "if_user_hour.parquet",
                         columns=["user_id", "day", "hour_of_day"] + [c for _, c in IF_MODELS])
    seeds_long = pd.read_parquet(if_dir / "if_user_day_seeds.parquet")
    zs = pd.read_parquet(zs_dir / "alerts_user_day.parquet")
    zs_curves = pd.read_parquet(zs_dir / "eval_q6_curves.parquet")
    zs_summary = json.loads((zs_dir / "eval_q6_summary.json").read_text())
    post_p = zs_dir / "alerts_user_day_post_review.parquet"
    zs_post = pd.read_parquet(post_p) if post_p.is_file() else None

    ud, _, meta = attach_redteam_labels(lanl, ud, pd.DataFrame({"dst_comp": pd.Series(dtype=str),
                                                                "day": pd.Series(dtype="int64")}))
    rt = ev.load_redteam(lanl)
    rt_eval = rt[rt["day"].between(*EVAL_DAYS)]
    n_ud = int(rt_eval[["user_id", "day"]].drop_duplicates().shape[0])
    n_ev = int(len(rt_eval))
    rt_first_hour = rt_eval.groupby(["user_id", "day"], as_index=False)["hour_of_day"].min().rename(
        columns={"hour_of_day": "rt_first_hour"})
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
    hit_cols = {"user_day": ("is_redteam", n_ud), "event": ("rt_event_count", n_ev)}
    ev_ud, q_ud = ud[ud["day"].between(*EVAL_DAYS)], ud[ud["day"].between(*QUIET_DAYS)]
    curves = ev.budget_curves(ev_ud, q_ud, IF_MODELS, hit_cols, "tv6_if",
                              latency=(uh[uh["day"].between(*EVAL_DAYS)], rt_first_hour))

    # harness check: the z-score curves recomputed here must equal the stored ones
    zs_ev, zs_q = zs[zs["day"].between(*EVAL_DAYS)], zs[zs["day"].between(*QUIET_DAYS)]
    zs_methods = (("full", "score_full"), ("no_ntlm", "score_no_ntlm"))
    re_zs = ev.budget_curves(zs_ev, zs_q, zs_methods, hit_cols, "pre_review")
    ref = zs_curves[(zs_curves["run_tag"] == "pre_review") & zs_curves["method"].isin(["full", "no_ntlm"])]
    cmp_cols = ["threshold", "alerts_per_day_eval", "alerts_per_day_quiet", "recall_user_day", "recall_event"]
    j = re_zs.merge(ref, on=["method", "target_budget"], suffixes=("", "_ref"))
    max_diff = max(float(np.abs(j[c] - j[c + "_ref"]).max()) for c in cmp_cols)
    check("K4", "pre-review z-score curves recomputed here equal eval_q6_curves.parquet",
          len(j) == len(re_zs) and max_diff < 1e-12, f"{len(j)} rows, max abs diff {max_diff:.1e}", "0")
    ref_post = zs_curves[(zs_curves["run_tag"] == "post_review") & zs_curves["method"].isin(["full", "no_ntlm"])]
    if zs_post is not None:
        re_post = ev.budget_curves(zs_post[zs_post["day"].between(*EVAL_DAYS)],
                                   zs_post[zs_post["day"].between(*QUIET_DAYS)], zs_methods, hit_cols, "post_review")
        jp = re_post.merge(ref_post, on=["method", "target_budget"], suffixes=("", "_ref"))
        max_diff_p = max(float(np.abs(jp[c] - jp[c + "_ref"]).max()) for c in cmp_cols) if len(jp) else float("inf")
        check("K4b", "post-review z-score curves (V7's main line) recomputed here equal eval_q6_curves.parquet",
              len(jp) == len(re_post) and max_diff_p < 1e-12, f"{len(jp)} rows, max abs diff {max_diff_p:.1e}", "0")

    # ---- seed sensitivity ---------------------------------------------------------------------------
    labels_ud = ud[["user_id", "day", "is_redteam", "rt_event_count"]]
    seed_rows = []
    for (model, seed), grp in seeds_long.groupby(["model", "seed"]):
        g = grp.merge(labels_ud, on=["user_id", "day"], how="left")
        c = ev.budget_curves(g[g["day"].between(*EVAL_DAYS)], g[g["day"].between(*QUIET_DAYS)],
                             ((model, "score"),), hit_cols, f"seed{seed}")
        c["seed"] = seed
        seed_rows.append(c[c["target_budget"].isin(ev.KEY_BUDGETS)])
    seed_df = pd.concat(seed_rows, ignore_index=True)
    seed_range = (seed_df.groupby(["method", "target_budget"])
                  .agg(recall_user_day_min=("recall_user_day", "min"), recall_user_day_max=("recall_user_day", "max"),
                       recall_event_min=("recall_event", "min"), recall_event_max=("recall_event", "max"),
                       quiet_min=("alerts_per_day_quiet", "min"), quiet_max=("alerts_per_day_quiet", "max"))
                  .reset_index())
    main_seed = int(json.loads((REPO / "reports" / "tv6" / "isolation_forest" / "manifest.json").read_text())["params"]["main_seed"])
    s0 = seed_df[seed_df["seed"] == main_seed].set_index(["method", "target_budget"])
    c0 = curves.set_index(["method", "target_budget"]).loc[s0.index]
    same_main = bool(np.allclose(s0["recall_event"], c0["recall_event"]) and np.allclose(s0["recall_user_day"], c0["recall_user_day"]))
    check("K5", f"seed {main_seed} in the seed table reproduces the main curves", same_main, same_main, True)

    # ---- what the IF adds next to the z-score ---------------------------------------------------------
    both = zs[["user_id", "day", "score_full", "score_no_ntlm", "primary_src_comp"]].merge(
        ud[["user_id", "day", "is_redteam", "rt_event_count"] + [c for _, c in IF_MODELS]], on=["user_id", "day"])
    zs_methods_all = [("full", "score_full"), ("no_ntlm", "score_no_ntlm")]
    pairs = list(PAIRS)
    if zs_post is not None:
        post = zs_post[["user_id", "day", "score_full", "score_no_ntlm", "review_rule"]].rename(
            columns={"score_full": "score_full_post", "score_no_ntlm": "score_no_ntlm_post"})
        n_before = len(both)
        both = both.merge(post, on=["user_id", "day"], how="left")
        check("K6", "post-review scores join 1:1 on (user, day)", len(both) == n_before and both["score_full_post"].notna().all(),
              f"{both['score_full_post'].notna().sum():,} of {n_before:,}", "all")
        zs_methods_all += [("full_post", "score_full_post"), ("no_ntlm_post", "score_no_ntlm_post")]
        pairs += list(POST_PAIRS)
    b_ev, b_q = both[both["day"].between(*EVAL_DAYS)], both[both["day"].between(*QUIET_DAYS)]
    n_eval_days, n_quiet_days = ev.N_EVAL_DAYS, ev.N_QUIET_DAYS
    compare = []
    for zs_m, zs_col, if_m in pairs:
        if_col = dict(IF_MODELS)[if_m]
        for b in ev.KEY_BUDGETS:
            x_t = ev.threshold_at_budget(b_ev[zs_col].to_numpy(), b)   # b_ev = the z-score's eval rows (K2)
            x_i = ev.threshold_at_budget(ev_ud[if_col].to_numpy(), b)
            at, ai = b_ev[zs_col] >= x_t, b_ev[if_col] >= x_i
            qt, qi = b_q[zs_col] >= x_t, b_q[if_col] >= x_i
            rt_mask = b_ev["is_redteam"]
            only_if = ai & ~at
            compare.append({
                "zscore_method": zs_m, "if_model": if_m, "budget": b,
                "zscore_recall_ud": round(float(b_ev.loc[at, "is_redteam"].sum()) / n_ud, 4),
                "if_recall_ud": round(float(b_ev.loc[ai, "is_redteam"].sum()) / n_ud, 4),
                "zscore_recall_ev": round(float(b_ev.loc[at, "rt_event_count"].sum()) / n_ev, 4),
                "if_recall_ev": round(float(b_ev.loc[ai, "rt_event_count"].sum()) / n_ev, 4),
                "rt_ud_both": int((at & ai & rt_mask).sum()),
                "rt_ud_only_zscore": int((at & ~ai & rt_mask).sum()),
                "rt_ud_only_if": int((only_if & rt_mask).sum()),
                "rt_ev_only_if": int(b_ev.loc[only_if & rt_mask, "rt_event_count"].sum()),
                "alerts_overlap_share": round(float((at & ai).sum()) / max(1, int(ai.sum())), 4),
                "extra_alerts_per_day_eval": round(float(only_if.sum()) / n_eval_days, 2),
                "extra_alerts_per_day_quiet": round(float((qi & ~qt).sum()) / n_quiet_days, 2),
                "extra_unlabelled_from_attacker_per_day": round(
                    float((only_if & ~rt_mask & (b_ev["primary_src_comp"] == ATTACKER)).sum()) / n_eval_days, 2),
                "union_alerts_per_day_eval": round(float((at | ai).sum()) / n_eval_days, 2),
                "union_recall_ud": round(float(b_ev.loc[at | ai, "is_redteam"].sum()) / n_ud, 4),
                "union_recall_ev": round(float(b_ev.loc[at | ai, "rt_event_count"].sum()) / n_ev, 4),
                "union_alerts_per_day_quiet": round(float((qt | qi).sum()) / n_quiet_days, 2),
            })
    compare_df = pd.DataFrame(compare)

    gain = []
    for base, plus in PROC_PAIRS:
        cb, cp = dict(IF_MODELS)[base], dict(IF_MODELS)[plus]
        for b in ev.KEY_BUDGETS:
            xb = ev.threshold_at_budget(ev_ud[cb].to_numpy(), b)
            xp = ev.threshold_at_budget(ev_ud[cp].to_numpy(), b)
            hb, hp = ev_ud[cb] >= xb, ev_ud[cp] >= xp
            rtm = ev_ud["is_redteam"]
            rb = seed_range.set_index(["method", "target_budget"]).loc[(base, b)]
            rp = seed_range.set_index(["method", "target_budget"]).loc[(plus, b)]
            gain.append({
                "without": base, "with": plus, "budget": b,
                "recall_ud_without": round(float(ev_ud.loc[hb, "is_redteam"].sum()) / n_ud, 4),
                "recall_ud_with": round(float(ev_ud.loc[hp, "is_redteam"].sum()) / n_ud, 4),
                "recall_ev_without": round(float(ev_ud.loc[hb, "rt_event_count"].sum()) / n_ev, 4),
                "recall_ev_with": round(float(ev_ud.loc[hp, "rt_event_count"].sum()) / n_ev, 4),
                "rt_ud_gained": int((hp & ~hb & rtm).sum()), "rt_ud_lost": int((hb & ~hp & rtm).sum()),
                "recall_ev_without_seed_range": f"{rb['recall_event_min']:.4f}-{rb['recall_event_max']:.4f}",
                "recall_ev_with_seed_range": f"{rp['recall_event_min']:.4f}-{rp['recall_event_max']:.4f}",
                "quiet_per_day_without": round(float((q_ud[cb] >= xb).sum()) / n_quiet_days, 2),
                "quiet_per_day_with": round(float((q_ud[cp] >= xp).sum()) / n_quiet_days, 2),
            })
    gain_df = pd.DataFrame(gain)

    # label-free: rank correlation of the two scores on eval user-days
    rho = pd.DataFrame([{"zscore": t, "if_model": i, "rho": round(float(b_ev[t].rank().corr(b_ev[i].rank())), 3)}
                        for t in ("score_full", "score_no_ntlm") for _, i in IF_MODELS])

    # Diagnostics. (a) The budget is set on days 4-30 as a whole, so a score that runs hot on a few days
    # spends most of its alerts there. (b) A fixed number of alerts every day, as a SOC with a daily capacity.
    all_methods = zs_methods_all + list(IF_MODELS)
    conc, perday = [], []
    for name, c in all_methods:
        x = ev.threshold_at_budget(b_ev[c].to_numpy(), CONC_BUDGET)
        per_day = both.loc[both[c] >= x].groupby("day").size().reindex(range(EVAL_DAYS[0], QUIET_DAYS[1] + 1), fill_value=0)
        ev_days = per_day.loc[EVAL_DAYS[0]:EVAL_DAYS[1]]
        conc.append({"method": name, "budget": CONC_BUDGET, "busiest_day": int(ev_days.idxmax()),
                     "alerts_on_busiest_day": int(ev_days.max()),
                     "share_of_eval_alerts_on_busiest_day": round(float(ev_days.max()) / max(1, int(ev_days.sum())), 3),
                     "days_without_alerts_4_30": int((ev_days == 0).sum()),
                     "median_alerts_per_day_4_30": float(ev_days.median()),
                     "mean_alerts_per_day_31_58": round(float(per_day.loc[QUIET_DAYS[0]:QUIET_DAYS[1]].mean()), 2)})
        rank = b_ev.groupby("day")[c].rank(method="first", ascending=False)
        for n_day in ev.KEY_BUDGETS:
            hit = b_ev[rank <= n_day]
            perday.append({"method": name, "alerts_per_day": n_day,
                           "recall_user_day": round(float(hit["is_redteam"].sum()) / n_ud, 4),
                           "recall_event": round(float(hit["rt_event_count"].sum()) / n_ev, 4)})
    conc_df, perday_df = pd.DataFrame(conc), pd.DataFrame(perday)

    # Floor rules at their own alerts/day. R1 needs NTLM, so the no-NTLM lists are read against R0.
    floor_rows = []
    for fname, f in zs_summary.get("floor_rules_user_day", {}).items():
        fb = float(f["alerts_per_day_eval"])
        for name, c in all_methods:
            x = ev.threshold_at_budget(b_ev[c].to_numpy(), fb)
            hit = b_ev[c] >= x
            floor_rows.append({
                "floor": fname, "floor_label": f["label"], "floor_alerts_per_day": round(fb, 2),
                "floor_recall_ud": f["recall_user_day"], "floor_recall_ev": f["recall_event"],
                "floor_quiet_per_day": f["alerts_per_day_quiet"], "method": name,
                "alerts_per_day_eval": round(float(hit.sum()) / n_eval_days, 2),
                "recall_ud": round(float(b_ev.loc[hit, "is_redteam"].sum()) / n_ud, 4),
                "recall_ev": round(float(b_ev.loc[hit, "rt_event_count"].sum()) / n_ev, 4),
                "quiet_per_day": round(float((b_q[c] >= x).sum()) / n_quiet_days, 2)})
    floor_df = pd.DataFrame(floor_rows)

    # Alerts on cold-start accounts (no remote logon in the 7 days before), as marked by the review rule.
    # Descriptive only: the IF lines are not changed.
    cold_rows = []
    if zs_post is not None:
        cold = b_ev["review_rule"].fillna("").str.contains("cold_start_account")
        for name, c in all_methods:
            x = ev.threshold_at_budget(b_ev[c].to_numpy(), CONC_BUDGET)
            hit = b_ev[c] >= x
            cold_rows.append({"method": name, "budget": CONC_BUDGET, "alerts_eval": int(hit.sum()),
                              "cold_start_alerts": int((hit & cold).sum()),
                              "cold_start_share": round(float((hit & cold).sum()) / max(1, int(hit.sum())), 3),
                              "cold_start_red_team_user_days": int((hit & cold & b_ev["is_redteam"]).sum())})
    cold_df = pd.DataFrame(cold_rows)

    rt_cov = ev_ud.loc[ev_ud["is_redteam"], "proc_coverage"]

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
    perday_df.to_csv(rep / "per_day_budget.csv", index=False)
    floor_df.to_csv(rep / "floor.csv", index=False)
    cold_df.to_csv(rep / "cold_start.csv", index=False)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))
    manifest = {
        "script": "analysis/evaluate_ml.py", "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__},
        "scoring_code": {"commit": (src / ".commit").read_text().strip() if (src / ".commit").is_file() else "unknown",
                         "evaluate_q6_sha256": sha256(src / "analysis" / "evaluate_q6.py")},
        "inputs": {p.name: sha256(p) for p in [if_dir / "if_user_day.parquet", if_dir / "if_user_hour.parquet",
                                               if_dir / "if_user_day_seeds.parquet", zs_dir / "alerts_user_day.parquet",
                                               zs_dir / "eval_q6_curves.parquet", zs_dir / "eval_q6_summary.json",
                                               post_p] if p.is_file()},
        "eval_days": list(EVAL_DAYS), "quiet_days": list(QUIET_DAYS),
        "denominators": {"user_days": n_ud, "events": n_ev},
        "outputs": {"eval_if_curves.parquet": {"rows": len(curves), "sha256": sha256(out_dir / "eval_if_curves.parquet")}},
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))

    zs_key = pd.concat([ref, ref_post.assign(method=ref_post["method"] + "_post")])
    recall = pd.concat([zs_key[zs_key["target_budget"].isin(ev.KEY_BUDGETS)].sort_values(["method", "target_budget"]),
                        curves.merge(seed_range, on=["method", "target_budget"])], ignore_index=True)
    write_report(rep / "report.md", manifest, checks,
                 {"recall": recall, "floor": floor_df, "gain": gain_df, "compare": compare_df, "rho": rho,
                  "conc": conc_df, "perday": perday_df, "cold": cold_df, "rt_cov": rt_cov, "budget": CONC_BUDGET})
    print(f"done in {time.time() - t_start:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
