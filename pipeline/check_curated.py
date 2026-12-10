#!/usr/bin/env python3
"""Check the curated layer against the clean layer and the raw flows (read only).

    python pipeline/check_curated.py --out <LANL_OUT> [--memory-limit 8GB]

Prints PASS/FAIL per check and exits with 1 if any check fails. Every check recomputes its number from the clean
or raw layer with a separate query, not from the SQL steps that built the table.
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    cur = sql_path(out / "curated")

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    views = {
        "auth": f"read_parquet('{sql_path(out / 'clean/auth/day=*/*.parquet')}', hive_partitioning=true)",
        "flows": f"read_parquet('{sql_path(out / 'flows/day=*/*.parquet')}', hive_partitioning=true)",
        "redteam": f"read_parquet('{sql_path(out / 'redteam/day=*/*.parquet')}', hive_partitioning=true)",
        "edge_day": f"read_parquet('{cur}/edge_day/day=*/*.parquet', hive_partitioning=true)",
        "host_day": f"read_parquet('{cur}/host_day/day=*/*.parquet', hive_partitioning=true)",
        "edge": f"read_parquet('{cur}/edge.parquet')",
        "dim_user": f"read_parquet('{cur}/dim_user.parquet')",
        "dim_host": f"read_parquet('{cur}/dim_host.parquet')",
        "flow_coverage": f"read_parquet('{cur}/flow_coverage.parquet')",
    }
    for name, src in views.items():
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM {src}")

    failed = []

    def check(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        if not ok:
            failed.append(name)

    def val(query):
        return con.execute(query).fetchone()[0]

    # 1. Keys are unique.
    for table, key in [("flow_coverage", "day"), ("edge_day", "day, src_user, src_comp, dst_comp"),
                       ("host_day", "day, host"), ("edge", "src_user, src_comp, dst_comp"),
                       ("dim_user", "src_user"), ("dim_host", "host")]:
        n, d = con.execute(f"SELECT count(*), count(DISTINCT ({key})) FROM {table}").fetchone()
        check(f"unique key {table}({key})", n == d, f"rows={n:,} distinct={d:,}")

    # 2. Totals match the clean layer.
    logon = val("SELECT count(*) FROM auth WHERE auth_orient = 'LogOn'")
    check("sum(edge_day.n_logon) = LogOn rows of clean auth", val("SELECT sum(n_logon) FROM edge_day") == logon, f"{logon:,}")
    check("sum(edge.n_logon) = LogOn rows of clean auth", val("SELECT sum(n_logon) FROM edge") == logon)
    check("sum(dim_user.n_logon) = LogOn rows of clean auth", val("SELECT sum(n_logon) FROM dim_user") == logon)
    ntlm = val("SELECT count(*) FROM auth WHERE auth_orient = 'LogOn' AND auth_type = 'NTLM'")
    check("sum(edge.n_ntlm) = NTLM LogOn rows of clean auth", val("SELECT sum(n_ntlm) FROM edge") == ntlm, f"{ntlm:,}")

    # 3. Entities match the clean layer.
    users = val("SELECT count(DISTINCT src_user) FROM auth WHERE auth_orient = 'LogOn'")
    check("dim_user rows = distinct users with a LogOn", val("SELECT count(*) FROM dim_user") == users, f"{users:,}")
    hosts = val("SELECT count(*) FROM (SELECT src_comp AS h FROM auth WHERE auth_orient = 'LogOn' "
                "UNION SELECT dst_comp FROM auth WHERE auth_orient = 'LogOn' UNION SELECT src_comp FROM flows)")
    check("dim_host rows = hosts in LogOn (src or dst) or flows (src)", val("SELECT count(*) FROM dim_host") == hosts, f"{hosts:,}")
    pairs = val("SELECT count(*) FROM (SELECT DISTINCT src_user, src_comp, dst_comp FROM auth WHERE auth_orient = 'LogOn')")
    check("edge rows = distinct (user, src, dst) of LogOn", val("SELECT count(*) FROM edge") == pairs, f"{pairs:,}")

    # 4. fanout_smb_rpc recomputed from raw flows: every host with flows, every day.
    bad = val("""
        WITH ref AS (
            SELECT day, src_comp AS host, count(*) AS n_flows,
                   count(DISTINCT CASE WHEN dst_port IN ('135','139','445') THEN dst_comp END) AS fanout
            FROM flows GROUP BY day, src_comp)
        SELECT count(*) FROM ref r LEFT JOIN host_day h USING (day, host)
        WHERE h.host IS NULL OR h.fanout_smb_rpc <> r.fanout OR h.n_flows_out <> r.n_flows""")
    check("host_day flow columns = raw flows (all days, all hosts)", bad == 0, f"mismatches={bad}")
    tot = val("SELECT sum(n_flows_out) FROM host_day")
    check("sum(host_day.n_flows_out) = flows rows", tot == val("SELECT count(*) FROM flows"), f"{tot:,}")

    # 5. NULL rule: flow columns are NULL exactly on days without flows; nothing else is NULL.
    check("flow columns NULL iff flow_coverage = 'none'",
          val("SELECT count(*) FROM host_day WHERE (flow_coverage = 'none') <> (fanout_smb_rpc IS NULL "
              "AND n_flows_out IS NULL)") == 0)
    for table in ["edge_day", "edge", "dim_user", "dim_host", "flow_coverage"]:
        cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
        n = val("SELECT count(*) FROM " + table + " WHERE " + " OR ".join(f"{c} IS NULL" for c in cols))
        check(f"no NULL in {table}", n == 0, f"rows with NULL={n}")
    n = val("SELECT count(*) FROM host_day WHERE day IS NULL OR host IS NULL OR flow_coverage IS NULL OR n_logon_out IS NULL "
            "OR n_logon_in IS NULL")
    check("no NULL in host_day key and auth columns", n == 0)

    # 6. Internal consistency.
    check("edge: first_day <= last_day, n_days <= last-first+1, n_ntlm <= n_logon, n_logon >= n_days",
          val("SELECT count(*) FROM edge WHERE first_day > last_day OR n_days > last_day - first_day + 1 "
              "OR n_ntlm > n_logon OR n_logon < n_days") == 0)
    check("edge.first_day = day of first_time",
          val("SELECT count(*) FROM edge WHERE (first_time - 1) // 86400 + 1 <> first_day") == 0)
    check("dim_host.role in (server, workstation, other)",
          val("SELECT count(*) FROM dim_host WHERE role NOT IN ('server','workstation','other')") == 0)

    # 7. Red team link (information, not a pass/fail on the data): do red team steps find their edge?
    total, found, first, ntlm_edges = con.execute("""
        SELECT count(*), count(e.src_user),
               count(*) FILTER (WHERE e.first_time BETWEEN r.time - 5 AND r.time + 5),
               count(*) FILTER (WHERE e.n_ntlm > 0)
        FROM redteam r LEFT JOIN edge e ON e.src_user = r."user" AND e.src_comp = r.src_comp AND e.dst_comp = r.dst_comp""").fetchone()
    print(f"INFO  red team steps {total}: edge found {found}, edge first seen within 5 s of the step {first}, "
          f"edge has NTLM logons {ntlm_edges}")

    print(f"\n{'ALL CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
