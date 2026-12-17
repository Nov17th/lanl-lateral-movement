#!/usr/bin/env python3
"""Q5: rank the SMB/RPC fan-out of source hosts (days 1-23) and compare red team, alert and ordinary hosts.

    python pipeline/run_q5.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/q5] [--alerts <alerts_user_day.parquet>]

Reads   <out>/curated/host_day/day=N/*.parquet   (curated layer, read only)
        <out>/redteam/day=N/*.parquet            (raw layer, read only)
        <alerts>                                 (default <out>/tv4/alerts_user_day.parquet; optional, the group
                                                  alert_top20 is empty without it)
Writes  <out>/q5/host_day_rank.parquet           one row per host and day (1-23): fan-out and its rank; names hosts,
                                                  so it stays in the data folder and is not committed
        <reports>/group_summary.csv              one row per group and flow coverage: counts and fan-out statistics

The CSV holds counts and statistics only, no host or user ID, so it can be committed. A re-run gives identical files.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
STEPS = HERE / "q5"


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
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "q5"), help="folder for the CSV file")
    ap.add_argument("--alerts", default=None, help="TV4 alerts_user_day.parquet (default: <out>/tv4/alerts_user_day.parquet)")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    reports = Path(args.reports)
    for sub in ("curated/host_day", "redteam"):
        if not (out / sub).is_dir():
            sys.exit(f"No {sub}/ folder in {out}")
    alerts = Path(args.alerts) if args.alerts else out / "tv4" / "alerts_user_day.parquet"

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    reports.mkdir(parents=True, exist_ok=True)
    (out / "q5").mkdir(exist_ok=True)

    hd = sql_path(out / "curated" / "host_day" / "day=*" / "*.parquet")
    con.execute(f"CREATE VIEW host_day AS SELECT * FROM read_parquet('{hd}', hive_partitioning=true)")
    rt = sql_path(out / "redteam" / "day=*" / "*.parquet")
    con.execute(f"CREATE VIEW redteam AS SELECT * FROM read_parquet('{rt}', hive_partitioning=true)")
    if alerts.is_file():
        con.execute(f"CREATE VIEW alerts AS SELECT * FROM read_parquet('{sql_path(alerts)}')")
    else:
        print(f"note: {alerts} not found, group alert_top20 will be empty", flush=True)
        con.execute("CREATE VIEW alerts AS SELECT NULL::BIGINT AS day, NULL::VARCHAR AS primary_src_comp, "
                    "NULL::FLOAT AS score_full, NULL::VARCHAR AS user_id, NULL::BOOLEAN AS is_redteam WHERE false")

    for prefix, label in (("01", "host_day_rank"), ("02", "group_member, group_summary")):
        t0 = time.time()
        con.execute(step_file(prefix).read_text(encoding="utf-8"))
        print(f"step {prefix} {label} [{time.time() - t0:.0f}s]", flush=True)

    target = out / "q5" / "host_day_rank.parquet"
    con.execute(f"COPY (SELECT * FROM host_day_rank ORDER BY day, host) TO '{sql_path(target)}' (FORMAT parquet)")
    print(f"wrote {target.name}: {con.execute('SELECT count(*) FROM host_day_rank').fetchone()[0]} rows")
    target = reports / "group_summary.csv"
    con.execute(f"COPY (SELECT * FROM group_summary ORDER BY grp, flow_coverage) TO '{sql_path(target)}' (HEADER, DELIMITER ',')")
    print(f"wrote {target.name}: {con.execute('SELECT count(*) FROM group_summary').fetchone()[0]} rows")


if __name__ == "__main__":
    main()
