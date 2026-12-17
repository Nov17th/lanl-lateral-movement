#!/usr/bin/env python3
"""Check the output of pipeline/run_review.py against the data (read only).

    python pipeline/check_review.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/review]

Prints PASS/FAIL per check and exits with 1 if any check fails. Counted again with pandas, separately from pipeline/review/*.sql:
  1. the items: the 20 shared alerts are the first 20 of the TV4 table; the C17693 items are exactly the edges of the red team
     host without a red team step of the same user, source and destination (recount, and none of them is labelled);
  2. the numbers behind Q2, Q6 (hour and history), Q7 and Q3, recounted from the clean layer and the curated tables;
  3. the labels follow the checklist rule from the Yes/No answers;
  4. for the 20 shared alerts, Q2, Q3, Q4, Q6 and Q7 equal the numbers of TV4 (if its table exists);
  5. the CSV files of the reports hold no host or user ID.
"""
import argparse
import os
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "review"))
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out, reports = Path(args.out), Path(args.reports)
    ev_file = out / "tv3" / "review_evidence_tv3.csv"
    if not ev_file.is_file():
        sys.exit(f"{ev_file} not found; run pipeline/run_review.py first")
    ev = pd.read_csv(ev_file)
    failed = []

    def check(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        if not ok:
            failed.append(name)

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    edge = pd.read_parquet(out / "curated" / "edge.parquet")
    rt = con.execute(f"SELECT user, src_comp, dst_comp, day FROM read_parquet('{sql_path(out / 'redteam/day=*/*.parquet')}', hive_partitioning=true)").df()

    # 1. Items.
    top50 = pd.read_csv(out / "tv4" / "manual_review_top50.csv")
    sh = ev[ev["kind"] == "shared"]
    check("shared items = first 20 alerts of the TV4 table, in order", list(sh["alert_id"]) == list(top50["alert_id"].head(20)))
    main_host = rt["src_comp"].value_counts().idxmax()
    e = edge[(edge["src_comp"] == main_host) & (~edge["is_local"])]
    labelled = set(zip(rt["user"], rt["src_comp"], rt["dst_comp"]))
    unl = e[[(u, s, d) not in labelled for u, s, d in zip(e["src_user"], e["src_comp"], e["dst_comp"])]]
    c = ev[ev["kind"] == "c17693"]
    check("C17693 items = edges of the main red team host without a red team step (recount)", len(c) == len(unl), f"items {len(c)}, recount {len(unl)}")
    check("the same (user, destination) pairs", set(zip(c["src_user"], c["dst_comp"])) == set(zip(unl["src_user"], unl["dst_comp"])))
    check("no C17693 item has a red team step of the same user, source and destination",
          not any((u, s_, d) in labelled for u, s_, d in zip(c["src_user"], c["src_comp"], c["dst_comp"])))
    ft = unl.set_index(["src_user", "dst_comp"])["first_time"]
    t_ok = all(ft[(u, d)] == t for u, d, t in zip(c["src_user"], c["dst_comp"], c["t"]))
    check("C17693 items: logon time t = first_time of the edge; day and hour follow from it", t_ok and
          all(int(d) == (int(t) - 1) // 86400 + 1 and int(h) == ((int(t) - 1) % 86400) // 3600 for d, h, t in zip(c["day"], c["hour"], c["t"])))
    check("alert IDs are unique", ev["alert_id"].is_unique)

    # 2. Numbers behind the questions, recounted for every item.
    days = sorted(ev["day"].unique())
    users = sorted(ev["src_user"].unique())
    con.register("users", pd.DataFrame({"src_user": users}))
    au = con.execute(f"""SELECT time, day, src_user, dst_comp, auth_type, logon_type
        FROM read_parquet('{sql_path(out / 'clean/auth/day=*/*.parquet')}', hive_partitioning=true)
        WHERE auth_orient = 'LogOn' AND src_comp <> dst_comp AND day <= {max(days)} AND src_user IN (SELECT src_user FROM users)""").df()
    au["hour"] = ((au["time"] - 1) % 86400) // 3600
    host_day = con.execute(f"SELECT day, host, n_logon_out FROM read_parquet('{sql_path(out / 'curated/host_day/day=*/*.parquet')}', hive_partitioning=true)").df()
    edge_day = con.execute(f"""SELECT day, src_user, dst_comp FROM read_parquet('{sql_path(out / 'curated/edge_day/day=*/*.parquet')}', hive_partitioning=true)
        WHERE NOT is_local AND day >= 31 AND src_user IN (SELECT src_user FROM users)""").df()
    by_user = {u: g for u, g in au.groupby("src_user")}
    bad = {"q2": [], "q6h": [], "q6hist": [], "q7": [], "q3": []}
    for r in ev.to_dict("records"):
        g = by_user.get(r["src_user"], au.iloc[0:0])
        hr = g[(g["day"] == r["day"]) & (g["hour"] == r["hour"])]
        if len(hr) != r["e_remote_logons"] and not (len(hr) == 0 and pd.isna(r["e_remote_logons"])):
            bad["q2"].append(r["alert_id"])
        elif len(hr) and abs((hr["logon_type"].isin(["Service", "Batch"])).mean() - r["e2_service_batch_share"]) > 1e-9:
            bad["q2"].append(r["alert_id"])
        if len(hr) and abs((hr["auth_type"] == "NTLM").mean() - r["e6_ntlm_hour"]) > 1e-9:
            bad["q6h"].append(r["alert_id"])
        h = g[g["day"] < r["day"]]
        if (len(h) == 0) != pd.isna(r["e6_ntlm_hist"]) or (len(h) and abs((h["auth_type"] == "NTLM").mean() - r["e6_ntlm_hist"]) > 1e-9):
            bad["q6hist"].append(r["alert_id"])
        n7 = host_day[(host_day["host"] == r["src_comp"]) & host_day["day"].between(r["day"] - 7, r["day"] - 1) & (host_day["n_logon_out"] > 0)]["day"].nunique()
        if n7 != r["e7_src_out_days_prev7"]:
            bad["q7"].append(r["alert_id"])
        q = edge_day[edge_day["src_user"] == r["src_user"]].groupby("day")["dst_comp"].nunique()
        if len(q) != (0 if pd.isna(r["e3_quiet_days"]) else r["e3_quiet_days"]) or (len(q) and q.median() != r["e3_median_dst"]):
            bad["q3"].append(r["alert_id"])
    check("Q2 logons and Service/Batch share = recount from the clean layer", not bad["q2"], f"different: {len(bad['q2'])}")
    check("Q6 NTLM share of the hour = recount", not bad["q6h"], f"different: {len(bad['q6h'])}")
    check("Q6 NTLM share before the day = recount (empty history = NULL)", not bad["q6hist"], f"different: {len(bad['q6hist'])}")
    check("Q7 days with a remote logon of the source host in [d-7, d-1] = recount from host_day", not bad["q7"], f"different: {len(bad['q7'])}")
    check("Q3 days 31-58 and median hosts per day = recount from edge_day", not bad["q3"], f"different: {len(bad['q3'])}")

    # 3. Labels follow the rule.
    def expect(r):
        if r["q1"] == "Yes":
            return "b"
        return "c" if sum(r[f"q{i}"] == "Yes" for i in range(5, 9)) >= 2 else "a"
    exp = ev.apply(expect, axis=1)
    check("label = (b) if Q1 Yes, (c) if 2 or more Yes in Q5-Q8, else (a)", bool((exp == ev["label"]).all()), f"different: {int((exp != ev['label']).sum())}")
    check("every (a) item has at least one reason", bool(ev.loc[ev["label"] == "a", "reasons"].notna().all()))

    # 4. Against TV4 on the shared alerts.
    t4f = out / "tv4" / "manual_review_top50_tv4.csv"
    if t4f.is_file():
        t4 = pd.read_csv(t4f).head(20).set_index("alert_id")
        s = sh.set_index("alert_id")
        pairs = [("e_remote_logons", "e_remote_logons"), ("e2_service_batch_share", "e2_service_batch_share"), ("e3_quiet_days", "e3_quiet_days"),
                 ("e3_median_dst", "e3_median_dst"), ("e4_median_users_day", "e4_median_users_day"), ("e6_ntlm_hour", "e6_ntlm_peak"),
                 ("e6_ntlm_hist", "e6_ntlm_hist"), ("e7_src_out_days_prev7", "e7_src_out_days_prev7"), ("e_user_days_prev7", "e_user_days_prev7")]
        for mine, theirs in pairs:
            a, b = s.loc[t4.index, mine].astype(float), t4[theirs].astype(float)
            ok = bool((((a - b).abs() < 1e-9) | (a.isna() & b.isna())).all())
            check(f"shared 20: {mine} = TV4 {theirs}", ok)
    else:
        print("SKIP  TV4 labels not found: evidence not compared with TV4")

    # 5. No IDs in the report files.
    for f in sorted(reports.glob("*.csv")):
        check(f"{f.name} has no host or user ID", not re.search(r"\b[CUR]\d{1,6}\b", f.read_text(encoding="utf-8")))

    print(f"\n{len(failed)} check(s) failed" if failed else "\nall checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
