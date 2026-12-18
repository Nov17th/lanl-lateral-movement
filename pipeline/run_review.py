#!/usr/bin/env python3
"""Review of alerts by TV3 (docs/review_checklist.md): the 20 shared alerts and the unlabelled logons of the red team host C17693.

    python pipeline/run_review.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/review]

Reads   <out>/clean/auth, <out>/curated/{edge.parquet,edge_day,host_day,dim_host.parquet}   (read only)
        <out>/proc, <out>/redteam                                                          (raw layer, read only)
        <out>/tv4/manual_review_top50.csv        the TV4 top-50 table: its first 20 rows are the shared alerts
        <out>/tv4/manual_review_top50_tv4.csv    TV4 labels (optional: only for the agreement)
Writes  <out>/tv3/review_evidence_tv3.csv   one row per item: the numbers behind each question, Yes/No/No data, label, note
        <out>/tv3/review_shared20_tv3.csv   alert_id and label of the 20 shared alerts (for analysis/apply_exclusions.py --tv3-csv)
        <out>/tv3/review_c_items_for_q4.csv the items labelled (c): user, source, destination, day, time (the input of Q4)
        <reports>/label_summary.csv         labels and (a) reasons per kind, with counts only
        <reports>/c17693_scope.csv          size of the C17693 case in the clean layer (edges, users, hosts)
        <reports>/agreement.csv             agreement and Cohen's Kappa with TV4, and the labels crossed

The first two files name users and hosts, so they stay in the data folder and are not committed. The reports hold counts only.
These labels come from the numbers by the rules of the checklist (the checklist gives no thresholds; they are the ones TV4 wrote in
analysis/review_evidence.py, so the two reviewers read the same rule). The counting code is separate from TV4's.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
STEPS = HERE / "review"
YES, NO, ND = "Yes", "No", "No data"

# Thresholds of the questions. Same values as TV4 (analysis/review_evidence.py docstring); change here and rerun.
SERVICE_BATCH_SHARE = 0.5   # Q2
REGULAR_DAYS = 20           # Q3: remote logons on at least this many of the 28 days 31-58 ...
REGULAR_MEDIAN_DST = 5      # ... with at least this many distinct hosts per such day (median)
SHARED_SERVER_USERS = 10    # Q4: median distinct users per day on the destination
NEW_EDGES = 3               # Q5: new edges from the source host in the same hour
NTLM_HOUR = 0.2             # Q6: NTLM share in the hour at least this ...
NTLM_HIST = 0.05            # ... while before that day it was below this
SRC_QUIET_DAYS = 1          # Q7: the source host made remote logons on at most this many of the 7 previous days
ATTACK_YES = 2              # label (c): at least this many Yes in Q5-Q8 (provisional, see the checklist)


def yn(cond):
    return YES if cond else NO


def isnull(x):
    return x is None or (isinstance(x, float) and np.isnan(x)) or x is pd.NA


def answers(r):
    """Yes / No / No data for the 8 questions from the e_* numbers of one item (a dict or a row)."""
    out = {}
    no_rows = isnull(r["e_remote_logons"]) or r["e_remote_logons"] == 0
    out["q1"] = ND if no_rows else yn(r["e1_bad_rows"] > 0)
    out["q2"] = ND if no_rows else yn(r["e2_service_batch_share"] >= SERVICE_BATCH_SHARE)
    out["q3"] = yn(not isnull(r["e3_quiet_days"]) and r["e3_quiet_days"] >= REGULAR_DAYS and r["e3_median_dst"] >= REGULAR_MEDIAN_DST)
    out["q4"] = yn(not isnull(r["e4_median_users_day"]) and r["e4_median_users_day"] >= SHARED_SERVER_USERS)
    out["q5"] = ND if isnull(r["e5_new_edges"]) else yn(r["e5_new_edges"] >= NEW_EDGES)
    out["q6"] = ND if isnull(r["e6_ntlm_hist"]) or isnull(r["e6_ntlm_hour"]) else yn(r["e6_ntlm_hour"] >= NTLM_HOUR and r["e6_ntlm_hist"] < NTLM_HIST)
    out["q7"] = ND if isnull(r["e7_src_first_day"]) or r["e7_src_first_day"] >= r["day"] else yn(r["e7_src_out_days_prev7"] <= SRC_QUIET_DAYS)
    out["q8"] = ND if isnull(r["e8_dst_has_proc_before"]) or not r["e8_dst_has_proc_before"] else yn(r["e8_new_procs_10min"] > 0)
    return out


def label(a, r):
    """(label, reasons) by the checklist: (b) if Q1; (c) if at least 2 Yes in Q5-Q8; else (a) with the reasons found."""
    if a["q1"] == YES:
        return "b", ["cleaning_error"]
    if sum(a[f"q{i}"] == YES for i in range(5, 9)) >= ATTACK_YES:
        return "c", []
    reasons = []
    if not isnull(r["e_user_days_prev7"]) and r["e_user_days_prev7"] == 0:
        reasons.append("cold_start_account")
    if a["q2"] == YES:
        reasons.append("service_or_batch")
    if a["q3"] == YES:
        reasons.append("regular_multi_host_account")
    if a["q4"] == YES:
        reasons.append("shared_server_destination")
    return "a", reasons or ["no_reason_found"]


def cohen_kappa(x, y):
    """Cohen's Kappa of two label lists of the same length."""
    n = len(x)
    p_o = sum(a == b for a, b in zip(x, y)) / n
    p_e = sum((x.count(k) / n) * (y.count(k) / n) for k in set(x) | set(y))
    return 1.0 if p_e == 1 else (p_o - p_e) / (1 - p_e)


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def step_file(prefix):
    found = sorted(STEPS.glob(f"{prefix}_*.sql"))
    if len(found) != 1:
        sys.exit(f"Expected one step file {prefix}_*.sql in {STEPS}, found {len(found)}")
    return found[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit; use 14GB on a 16 GB machine")
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "review"), help="folder for the CSV files")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out, reports = Path(args.out), Path(args.reports)
    top50 = out / "tv4" / "manual_review_top50.csv"
    if not top50.is_file():
        sys.exit(f"{top50} not found: TV4 must run analysis/export_manual_review.py first")
    shared = pd.read_csv(top50).head(20)[["alert_id", "user_id", "day", "peak_hour", "primary_src_comp", "top_dst_comp"]]

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    hive = lambda sub: f"read_parquet('{sql_path(out / sub)}', hive_partitioning=true)"  # noqa: E731
    con.execute(f"CREATE VIEW clean_auth AS SELECT * FROM {hive('clean/auth/day=*/*.parquet')}")
    con.execute(f"CREATE VIEW edge AS SELECT * FROM read_parquet('{sql_path(out / 'curated/edge.parquet')}')")
    con.execute(f"CREATE VIEW edge_day AS SELECT * FROM {hive('curated/edge_day/day=*/*.parquet')}")
    con.execute(f"CREATE VIEW host_day AS SELECT * FROM {hive('curated/host_day/day=*/*.parquet')}")
    con.execute(f"CREATE VIEW dim_host AS SELECT * FROM read_parquet('{sql_path(out / 'curated/dim_host.parquet')}')")
    con.execute(f"CREATE VIEW redteam AS SELECT * FROM {hive('redteam/day=*/*.parquet')}")
    con.execute(f"CREATE VIEW proc AS SELECT * FROM {hive('proc/day=*/*.parquet')}")
    con.register("shared", shared)

    for prefix, name in (("01", "items"), ("02", "logons"), ("03", "evidence"), ("04", "proc"), ("05", "scope")):
        t0 = time.time()
        con.execute(step_file(prefix).read_text(encoding="utf-8"))
        print(f"step {prefix} {name} [{time.time() - t0:.0f}s]", flush=True)
    ev = con.execute("SELECT * FROM ev JOIN e8 USING (alert_id) ORDER BY kind DESC, day, alert_id").df()
    n = ev["kind"].value_counts().to_dict()
    print(f"items: {n}", flush=True)
    scope = con.execute("SELECT * FROM c17693_scope").df()
    unlabelled = int(scope.set_index("metric").loc["edges_unlabelled", "value"])
    if unlabelled != n.get("c17693", 0):
        sys.exit(f"edges_unlabelled ({unlabelled}) differs from the c17693 items ({n.get('c17693', 0)})")

    rows = []
    for r in ev.to_dict("records"):
        a = answers(r)
        lab, reasons = label(a, r)
        rows.append({**r, **a, "label": lab, "reasons": "; ".join(reasons)})
    res = pd.DataFrame(rows)
    # shared alerts in the order of the TV4 table, so head(20) of both files is the same set
    order = {k: i for i, k in enumerate(shared["alert_id"])}
    res["_o"] = res.apply(lambda r: order.get(r["alert_id"], 10**6) if r["kind"] == "shared" else 10**6 + r.name, axis=1)
    res = res.sort_values("_o").drop(columns="_o")

    (out / "tv3").mkdir(exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    scope.to_csv(reports / "c17693_scope.csv", index=False)
    res.to_csv(out / "tv3" / "review_evidence_tv3.csv", index=False)
    sh = res[res["kind"] == "shared"]
    sh[["alert_id", "label"]].to_csv(out / "tv3" / "review_shared20_tv3.csv", index=False)

    # counts only, no IDs
    summ = []
    for (kind, lab), g in res.groupby(["kind", "label"]):
        row = {"kind": kind, "label": lab, "items": len(g)}
        for k in ("cold_start_account", "service_or_batch", "regular_multi_host_account", "shared_server_destination", "no_reason_found"):
            row[f"reason_{k}"] = int(g["reasons"].str.contains(k).sum())
        for q in range(1, 9):
            row[f"q{q}_yes"] = int((g[f"q{q}"] == YES).sum())
            row[f"q{q}_no_data"] = int((g[f"q{q}"] == ND).sum())
        if kind == "c17693":
            row["rt_same_user_same_host"] = int((g["v_rt_user_src"] > 0).sum())
            row["rt_same_user_same_host_same_day"] = int((g["v_rt_user_src_day"] > 0).sum())
            row["rt_host_has_labelled_steps_that_day"] = int((g["v_rt_src_day_any_user"] > 0).sum())
            row["edge_all_ntlm"] = int((g["v_edge_ntlm"] == g["v_edge_logons"]).sum())
        summ.append(row)
    pd.DataFrame(summ).sort_values(["kind", "label"]).to_csv(reports / "label_summary.csv", index=False)

    # (c) items for Q4 (spread tree): who logged on where, when. Names users and hosts: stays in the data folder.
    res[res["label"] == "c"][["kind", "alert_id", "src_user", "src_comp", "dst_comp", "day", "t"]].to_csv(out / "tv3" / "review_c_items_for_q4.csv", index=False)

    tv4_file = out / "tv4" / "manual_review_top50_tv4.csv"
    if tv4_file.is_file():
        t4 = pd.read_csv(tv4_file)[["alert_id", "label"]].head(20).rename(columns={"label": "tv4"})
        m = t4.merge(sh[["alert_id", "label"]].rename(columns={"label": "tv3"}), on="alert_id")
        agree = int((m["tv4"] == m["tv3"]).sum())
        kappa = cohen_kappa(list(m["tv4"]), list(m["tv3"]))
        print(f"agreement with TV4: {agree}/{len(m)}  Kappa {kappa:.3f}")
        cross = pd.crosstab(m["tv4"], m["tv3"])
        print(cross.to_string())
        rows = [{"n_shared": len(m), "agree": agree, "kappa": round(kappa, 3), "tv4_label": a, "tv3_label": b, "n": int(cross.loc[a, b])}
                for a in cross.index for b in cross.columns]
        pd.DataFrame(rows).to_csv(reports / "agreement.csv", index=False)
        dis = m[m["tv4"] != m["tv3"]]
        if len(dis):
            print("disagreements (alert_id, TV4, TV3):")
            print(dis.to_string(index=False))
    else:
        print(f"note: {tv4_file} not found, agreement not computed")
    print(res.groupby(["kind", "label"]).size().to_string())


if __name__ == "__main__":
    main()
