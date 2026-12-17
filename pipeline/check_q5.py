#!/usr/bin/env python3
"""Check the output of pipeline/run_q5.py against the data (read only).

    python pipeline/check_q5.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/q5]

Prints PASS/FAIL per check and exits with 1 if any check fails. Counted again, with code written separately from
pipeline/q5/*.sql:
  1. fan-out of every host and day (1-23) from the RAW flows, one day at a time, against <out>/q5/host_day_rank.parquet;
  2. the rank, with pandas instead of SQL;
  3. the red team steps and the alert group of group_summary.csv, from the raw red team table and the TV4 alerts;
  4. the rank column of TV4 (alerts_user_day.src_fanout_rank_pct), if the TV4 alerts exist;
  5. the CSV holds no host or user ID.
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
LAST_DAY = 23


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "q5"))
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out, reports = Path(args.out), Path(args.reports)
    rank_file = out / "q5" / "host_day_rank.parquet"
    summary_file = reports / "group_summary.csv"
    for f in (rank_file, summary_file):
        if not f.is_file():
            sys.exit(f"{f} not found; run pipeline/run_q5.py first")

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    failed = []

    def check(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        if not ok:
            failed.append(name)

    rank = pd.read_parquet(rank_file)
    summary = pd.read_csv(summary_file, keep_default_na=False, na_values=[""])

    # 1. Fan-out from the raw flows. A host that appears in flows with no SMB/RPC flow has fan-out 0.
    mismatch, missing, extra, positive = [], [], [], 0
    by_day = {d: g.set_index("host")["fanout_smb_rpc"] for d, g in rank.groupby("day")}
    for day in range(1, LAST_DAY + 1):
        raw = con.execute(f"""
            SELECT src_comp AS host, count(DISTINCT dst_comp) AS fanout FROM read_parquet('{sql_path(out / 'flows' / f'day={day}' / '*.parquet')}')
            WHERE dst_port IN ('135', '139', '445') GROUP BY src_comp""").df().set_index("host")["fanout"]
        mine = by_day.get(day, pd.Series(dtype="int64"))
        positive += len(raw)
        joined = pd.concat([raw.rename("raw"), mine.rename("mine")], axis=1)
        mismatch += [day] * int(((joined["raw"].notna()) & (joined["mine"].notna()) & (joined["raw"] != joined["mine"])).sum())
        missing += [day] * int((joined["raw"].notna() & joined["mine"].isna()).sum())
        extra += [day] * int(((joined["raw"].isna()) & (joined["mine"] > 0)).sum())
    check("fan-out of all days 1-23 = recount from raw flows", not mismatch, f"host-days with fan-out>0 in raw flows: {positive:,}; different: {len(mismatch)}")
    check("every host with an SMB/RPC flow is in the rank table", not missing, f"missing: {len(missing)}")
    check("no host has fan-out>0 in the table but none in the raw flows", not extra, f"extra: {len(extra)}")

    # 2. Days and coverage.
    check("ranked days are 1-23 only", int(rank["day"].min()) == 1 and int(rank["day"].max()) == LAST_DAY, f"{rank['day'].min()}..{rank['day'].max()}")
    cov = rank.groupby("day")["flow_coverage"].agg(lambda s: set(s))
    check("coverage is full on days 1-15 and partial on days 16-23",
          all(cov[d] == {"full"} for d in range(1, 16)) and all(cov[d] == {"partial"} for d in range(16, 24)))
    check("no fan-out is NULL in the rank table", int(rank["fanout_smb_rpc"].isna().sum()) == 0)

    # 3. The rank, with pandas: (hosts with a smaller fan-out) / (hosts - 1).
    bad_all = bad_active = 0
    for day, g in rank.groupby("day"):
        expect = (g["fanout_smb_rpc"].rank(method="min") - 1) / (len(g) - 1)
        bad_all += int((np.abs(expect - g["rank_all"]) > 1e-9).sum())
        act = g[g["n_flows_out"] > 0]
        expect = (act["fanout_smb_rpc"].rank(method="min") - 1) / (len(act) - 1)
        bad_active += int((np.abs(expect - act["rank_active"]) > 1e-9).sum())
        bad_active += int(g.loc[g["n_flows_out"] == 0, "rank_active"].notna().sum())
    check("rank_all = pandas recount", bad_all == 0, f"different: {bad_all}")
    check("rank_active = pandas recount, NULL for hosts without flows", bad_active == 0, f"different: {bad_active}")

    # 4. Red team group, from the raw red team table.
    rt = con.execute(f"SELECT day, src_comp AS host FROM read_parquet('{sql_path(out / 'redteam' / 'day=*' / '*.parquet')}', hive_partitioning=true)").df()
    main_host = rt["host"].value_counts().idxmax()
    rt23 = rt[rt["day"] <= LAST_DAY].drop_duplicates()
    rt23["is_main"] = rt23["host"] == main_host
    row = lambda grp, cov_: summary[(summary["grp"] == grp) & (summary["flow_coverage"] == cov_)]
    for grp, want in (("redteam_main_host", int(rt23["is_main"].sum())), ("redteam_other_hosts", int((~rt23["is_main"]).sum()))):
        got = int(row(grp, "all")["member_days"].iloc[0])
        check(f"{grp}: member days = host-days with a red team step on days 1-23", got == want, f"CSV {got}, recount {want}")
    off = rank[rank["host"].isin(set(rt23["host"]))].merge(rt23[["day", "host"]], on=["day", "host"], how="left", indicator=True)
    off = off[off["_merge"] == "left_only"]
    for grp, want in (("redteam_main_host_off", int((off["host"] == main_host).sum())), ("redteam_other_hosts_off", int((off["host"] != main_host).sum()))):
        got = int(row(grp, "all")["member_days"].iloc[0])
        check(f"{grp}: member days = those hosts' ranked days without a step", got == want, f"CSV {got}, recount {want}")
    check("all_hosts: member days = rows of the rank table", int(row("all_hosts", "all")["member_days"].iloc[0]) == len(rank))
    for grp in summary["grp"].unique():
        parts = summary[(summary["grp"] == grp) & (summary["flow_coverage"] != "all")]["member_days"].sum()
        total = int(row(grp, "all")["member_days"].iloc[0])
        check(f"{grp}: full + partial + no_rank = all", parts == total, f"{parts} vs {total}")

    # 5. Alert group and the TV4 rank column.
    alerts_file = out / "tv4" / "alerts_user_day.parquet"
    if alerts_file.is_file():
        al = pd.read_parquet(alerts_file, columns=["day", "user_id", "primary_src_comp", "score_full", "is_redteam", "src_fanout_rank_pct"])
        sel = al[(~al["is_redteam"]) & al["day"].between(4, LAST_DAY)].sort_values(["day", "score_full", "user_id"], ascending=[True, False, True])
        top = sel.groupby("day").head(20)[["day", "primary_src_comp"]].drop_duplicates()
        got = int(row("alert_top20", "all")["member_days"].iloc[0])
        check("alert_top20: member days = distinct (day, source host) of the 20 top non-red-team alerts per day", got == len(top), f"CSV {got}, recount {len(top)}")
        j = al[al["day"] <= LAST_DAY].merge(rank[["day", "host", "rank_all"]], left_on=["day", "primary_src_comp"], right_on=["day", "host"], how="left")
        both = j["src_fanout_rank_pct"].notna() & j["rank_all"].notna()
        same = np.abs(j.loc[both, "src_fanout_rank_pct"] - j.loc[both, "rank_all"]) < 1e-9
        check("TV4 src_fanout_rank_pct = rank_all for alerts of days 1-23", bool(same.all()),
              f"compared {int(both.sum()):,}; different {int((~same).sum())}; TV4 has rank but I do not {int((j['src_fanout_rank_pct'].notna() & j['rank_all'].isna()).sum())}; "
              f"I have rank but TV4 does not {int((j['src_fanout_rank_pct'].isna() & j['rank_all'].notna()).sum())}")
        late = al[al["day"] > LAST_DAY]
        check("TV4 gives no rank after day 23", int(late["src_fanout_rank_pct"].notna().sum()) == 0, f"alerts after day 23: {len(late):,}")
    else:
        print("SKIP  TV4 alerts not found: alert group and TV4 rank column not checked")

    # 6. No IDs in the CSV.
    text = summary_file.read_text(encoding="utf-8")
    check("group_summary.csv has no host or user ID", not re.search(r"\b[CUR]\d{1,6}\b", text))

    print(f"\n{len(failed)} check(s) failed" if failed else "\nall checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
