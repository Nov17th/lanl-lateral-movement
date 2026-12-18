#!/usr/bin/env python3
"""Evidence for the ATT&CK techniques of Q4, counted from the red team steps: the kind of account each step used, the
authentication fields of its logon in auth, and the ports of the flows between its two hosts.

    python analysis/attack_evidence.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/q4]

Reads   <out>/redteam, <out>/auth of the red team days, <out>/flows of the red team days in FLOW_DAYS
        <out>/analysis/spread/remote_logon.parquet   the other remote logons, to compare their flows
Writes  <reports>/attack_accounts.csv   labelled steps and accounts by kind of account: domain account, local account
                                        of the destination host, local account of another host (T1078.002, .003)
        <reports>/attack_auth.csv       labelled steps by authentication type, logon type, orientation and outcome of
                                        their logon in auth: same second, account, source and destination (T1021,
                                        T1550.002)
        <reports>/attack_flows.csv      host pair-days with a flow from source to destination that day, and red team
                                        steps with a flow between their two hosts within WINDOW seconds; how many
                                        of them have one on an SMB or RPC port (T1021.002)

The reports hold counts only.
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from analysis.evaluate_spread import open_auth  # noqa: E402
from analysis.spread import open_redteam, open_remote_logon, sql_path  # noqa: E402
from dashboard import spread_data as sd  # noqa: E402

# Flows drop from 5-11M a day to about 1M after day 15 (reports/data_check/coverage_by_day.csv), so only these days
# are compared.
FLOW_DAYS = range(1, 16)
# A logon and the flow that carries it come from two logs; the window allows for their clocks to differ.
WINDOW = 60
SMB, RPC = ["445", "139"], ["135"]  # destination ports
ACCOUNT_KINDS = ["domain account", "local account of the destination", "local account of another host"]


def open_flows(con, out, days):
    """A view named flows over the flows of the given days."""
    files = [sql_path(Path(out) / "flows" / f"day={d}" / "*.parquet") for d in days]
    con.execute(f"CREATE OR REPLACE VIEW flows AS SELECT * FROM read_parquet({files}, hive_partitioning=true)")


def account_kinds(con):
    """Labelled steps (identical rows kept) and accounts by kind of account. An account named after a host (user@C123)
    is a local account of that host; any other domain is a domain account."""
    table = con.execute("""
        SELECT CASE WHEN split_part("user", '@', 2) = dst_comp THEN 'local account of the destination'
                    WHEN regexp_full_match(split_part("user", '@', 2), 'C[0-9]+') THEN 'local account of another host'
                    ELSE 'domain account' END AS kind,
               count(*) AS steps, count(DISTINCT "user") AS accounts
        FROM redteam GROUP BY 1""").df().set_index("kind")
    return table.reindex(ACCOUNT_KINDS, fill_value=0).rename_axis("kind").reset_index()


def auth_fields(con):
    """Labelled steps by the fields of their logon in auth: the same second, account, source and destination. A step
    whose rows differ in a field counts once under each."""
    return con.execute("""
        WITH rt AS (SELECT row_number() OVER () AS step, * FROM redteam)
        SELECT auth_type, logon_type, auth_orient, outcome, count(DISTINCT step) AS steps
        FROM rt JOIN auth a ON a.time = rt.time AND a.src_user = rt."user" AND a.src_comp = rt.src_comp
                           AND a.dst_comp = rt.dst_comp
        GROUP BY ALL ORDER BY steps DESC""").df()


def flow_pairs(con, days):
    """Host pair-days of the red team steps and of the other remote logons on the given days: how many have a flow
    from source to destination that day, on an SMB port, on an RPC port."""
    return con.execute("""
        WITH red AS (SELECT DISTINCT day, src_comp, dst_comp FROM redteam WHERE list_contains($days, day)),
        other AS (SELECT DISTINCT day, src_comp, dst_comp FROM remote_logon WHERE list_contains($days, day)
                  EXCEPT SELECT * FROM red),
        p AS (SELECT 'red team' AS "group", * FROM red UNION ALL SELECT 'other remote logons', * FROM other),
        f AS (SELECT day, src_comp, dst_comp, bool_or(list_contains($smb, dst_port)) AS smb,
                     bool_or(list_contains($rpc, dst_port)) AS rpc
              FROM flows SEMI JOIN p USING (day, src_comp, dst_comp) GROUP BY ALL)
        SELECT 'host pair-days' AS unit, "group", count(*) AS total, count(f.day) AS with_flow,
               count(*) FILTER (WHERE f.smb) AS with_smb, count(*) FILTER (WHERE f.rpc) AS with_rpc
        FROM p LEFT JOIN f USING (day, src_comp, dst_comp) GROUP BY "group" ORDER BY "group" <> 'red team'""",
                       {"days": list(days), "smb": SMB, "rpc": RPC}).df()


def flows_near_steps(con, days):
    """Red team steps on the given days (steps at the same second between the same two hosts count once) with a flow
    between their two hosts, either way, within WINDOW seconds. A flow on an SMB or RPC port counts only from source
    to destination."""
    return con.execute("""
        WITH s AS (SELECT DISTINCT time, src_comp, dst_comp FROM redteam WHERE list_contains($days, day)),
        f AS (SELECT * FROM flows SEMI JOIN (SELECT src_comp, dst_comp FROM s UNION SELECT dst_comp, src_comp FROM s)
              USING (src_comp, dst_comp)),
        m AS (SELECT s.time, s.src_comp, s.dst_comp,
                     bool_or(f.src_comp = s.src_comp AND list_contains($smb, f.dst_port)) AS smb,
                     bool_or(f.src_comp = s.src_comp AND list_contains($rpc, f.dst_port)) AS rpc
              FROM s JOIN f ON f.time BETWEEN s.time - $window AND s.time + $window
                           AND ((f.src_comp = s.src_comp AND f.dst_comp = s.dst_comp)
                                OR (f.src_comp = s.dst_comp AND f.dst_comp = s.src_comp))
              GROUP BY ALL)
        SELECT $unit AS unit, 'red team' AS "group", (SELECT count(*) FROM s) AS total,
               count(*) AS with_flow, count(*) FILTER (WHERE smb) AS with_smb, count(*) FILTER (WHERE rpc) AS with_rpc
        FROM m""", {"days": list(days), "smb": SMB, "rpc": RPC, "window": WINDOW,
                    "unit": f"steps, flow within {WINDOW} s"}).df()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit")
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "q4"), help="folder for the CSV files")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out, reports = Path(args.out), Path(args.reports)

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    if not open_redteam(con, out):
        sys.exit(f"{out / 'redteam'} not found: the labels are needed")
    open_remote_logon(con, sd.remote_logon_path(out))
    open_auth(con, out)
    days = [d for (d,) in con.execute("SELECT DISTINCT day FROM redteam ORDER BY day").fetchall() if d in FLOW_DAYS]
    open_flows(con, out, days)

    accounts, fields = account_kinds(con), auth_fields(con)
    flows = pd.concat([flow_pairs(con, days), flows_near_steps(con, days)], ignore_index=True)

    reports.mkdir(parents=True, exist_ok=True)
    accounts.to_csv(reports / "attack_accounts.csv", index=False)
    fields.to_csv(reports / "attack_auth.csv", index=False)
    flows.to_csv(reports / "attack_flows.csv", index=False)
    for table in (accounts, fields, flows):
        print(table.to_string(index=False), end="\n\n")
    print(f"Flows compared on days {', '.join(map(str, days))}; counts in {reports}")


if __name__ == "__main__":
    main()
