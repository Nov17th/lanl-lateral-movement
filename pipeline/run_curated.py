#!/usr/bin/env python3
"""Build the curated layer (pipeline/curated/*.sql) with DuckDB from the clean auth layer and the raw flows.

    python pipeline/run_curated.py --out <LANL_OUT> [--memory-limit 14GB] [--days 1-5] [--stats stats.csv]

Reads   <out>/clean/auth/day=N/*.parquet   (clean layer, read only)
        <out>/flows/day=N/*.parquet        (raw layer, read only)
Writes  <out>/curated/flow_coverage.parquet            step 0  one row per day
        <out>/curated/edge_day/day=N/*.parquet         step 1  per day
        <out>/curated/host_day/day=N/*.parquet         step 2  per day
        <out>/curated/edge.parquet                     step 3  all days
        <out>/curated/dim_user.parquet                 step 4  all days
        <out>/curated/dim_host.parquet                 step 5  all days

Steps 1-2 run one day at a time to keep memory low; steps 3-5 read every edge_day file found, so after a run with
--days they cover only the days built so far. Each step is one SQL file that creates a table named after its
purpose; the runner only feeds it input views and writes the result.
"""
import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.layer_manifest import DEFAULT_LINEAGE_DIR, print_manifest_summary, write_manifest  # noqa: E402

STEPS = HERE / "curated"


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def parse_days(spec, available):
    if not spec:
        return available
    days = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        days.update(range(int(a), int(b or a) + 1))
    return [d for d in available if d in days]


def step_file(prefix):
    found = sorted(STEPS.glob(f"{prefix}_*.sql"))
    if len(found) != 1:
        sys.exit(f"Expected one step file {prefix}_*.sql in {STEPS}, found {len(found)}")
    return found[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit; use 14GB on a 16 GB machine")
    ap.add_argument("--days", help="days to run, e.g. 1-5 or 1,7,10-12 (default: every day found)")
    ap.add_argument("--stats", help="write per-day row counts to this CSV file")
    ap.add_argument("--manifest-only", action="store_true",
                    help="write the curated manifest for existing data without rebuilding")
    ap.add_argument("--lineage-dir", default=str(DEFAULT_LINEAGE_DIR),
                    help="directory for counts-only manifest copy (default: reports/lineage)")
    ap.add_argument("--no-lineage-copy", action="store_true", help="skip writing reports/lineage copy")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    cur = out / "curated"
    lineage_dir = None if args.no_lineage_copy else args.lineage_dir

    if args.manifest_only:
        manifest = write_manifest(out, "curated", lineage_dir=lineage_dir)
        print_manifest_summary(manifest)
        return

    available = sorted(int(m.group(1)) for p in (out / "clean" / "auth").glob("day=*")
                       if (m := re.fullmatch(r"day=(\d+)", p.name)))
    days = parse_days(args.days, available)
    if not days:
        sys.exit(f"No clean/auth/day=N folders found in {out}; run pipeline/run_clean_auth.py first")

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    cur.mkdir(parents=True, exist_ok=True)

    def one(query):
        return con.execute(query).fetchone()

    def write_table(table, target, partition=False):
        if partition:
            con.execute(f"COPY {table} TO '{sql_path(target)}' "
                        f"(FORMAT parquet, PARTITION_BY (day), WRITE_PARTITION_COLUMNS true, OVERWRITE_OR_IGNORE true)")
        else:
            con.execute(f"COPY {table} TO '{sql_path(target)}' (FORMAT parquet)")

    # Input views. The clean layer stores day inside the files; raw flows get it from the folder name.
    auth_glob = sql_path(out / "clean" / "auth" / "day=*" / "*.parquet")
    flows_glob = sql_path(out / "flows" / "day=*" / "*.parquet")
    con.execute(f"CREATE OR REPLACE VIEW auth_all AS SELECT * FROM read_parquet('{auth_glob}', hive_partitioning=true)")
    con.execute(f"CREATE OR REPLACE VIEW flows_all AS SELECT * FROM read_parquet('{flows_glob}', hive_partitioning=true)")
    con.execute("CREATE OR REPLACE TABLE auth_days AS SELECT unnest(range(1, 59)) AS day")

    # Step 0: flow coverage per day.
    t0 = time.time()
    con.execute(step_file("00").read_text(encoding="utf-8"))
    write_table("flow_coverage", cur / "flow_coverage.parquet")
    print("step 0 flow_coverage:", con.execute("SELECT flow_coverage, count(*) FROM flow_coverage GROUP BY 1 ORDER BY 1").fetchall(),
          f"[{time.time() - t0:.0f}s]", flush=True)

    # Steps 1-2: per day.
    header = ["day", "auth_logon_rows", "edge_day_rows", "edge_day_logons", "host_day_rows", "flow_coverage"]
    rows = []
    s1, s2 = step_file("01"), step_file("02")
    print(f"{len(days)} day(s)")
    for day in days:
        t0 = time.time()
        con.execute(f"CREATE OR REPLACE TABLE cur_day AS SELECT {int(day)}::BIGINT AS day")
        con.execute(f"CREATE OR REPLACE VIEW auth_day AS SELECT * FROM auth_all WHERE day = {int(day)}")
        con.execute(f"CREATE OR REPLACE VIEW flows_day AS SELECT * FROM flows_all WHERE day = {int(day)}")
        con.execute(s1.read_text(encoding="utf-8"))
        con.execute(s2.read_text(encoding="utf-8"))
        logon_rows = one("SELECT count(*) FROM auth_day WHERE auth_orient = 'LogOn'")[0]
        edge_rows, edge_logons = one("SELECT count(*), coalesce(sum(n_logon), 0) FROM edge_day")
        host_rows = one("SELECT count(*) FROM host_day")[0]
        cov = one(f"SELECT flow_coverage FROM flow_coverage WHERE day = {int(day)}")[0]
        if edge_logons != logon_rows:
            sys.exit(f"day {day}: edge_day logons {edge_logons} != LogOn rows in clean {logon_rows}")
        write_table("edge_day", cur / "edge_day", partition=True)
        write_table("host_day", cur / "host_day", partition=True)
        rows.append([day, logon_rows, edge_rows, edge_logons, host_rows, cov])
        print(f"day {day:>2}: LogOn {logon_rows:>10,} -> edges {edge_rows:>9,}, host rows {host_rows:>6,}, "
              f"flows {cov:<7} [{time.time() - t0:.0f}s]", flush=True)

    # Steps 3-5: all days found in curated/edge_day.
    edge_glob = sql_path(cur / "edge_day" / "day=*" / "*.parquet")
    con.execute(f"CREATE OR REPLACE VIEW edge_day_all AS SELECT * FROM read_parquet('{edge_glob}', hive_partitioning=true)")
    host_glob = sql_path(cur / "host_day" / "day=*" / "*.parquet")
    con.execute(f"CREATE OR REPLACE VIEW host_day_all AS SELECT * FROM read_parquet('{host_glob}', hive_partitioning=true)")
    for prefix, table in [("03", "edge"), ("04", "dim_user"), ("05", "dim_host")]:
        files = sorted(STEPS.glob(f"{prefix}_*.sql"))
        if not files:
            print(f"step {prefix}: no SQL file yet, skipped")
            continue
        t0 = time.time()
        con.execute(files[0].read_text(encoding="utf-8"))
        write_table(table, cur / f"{table}.parquet")
        print(f"step {prefix} {table}: {one(f'SELECT count(*) FROM {table}')[0]:,} rows [{time.time() - t0:.0f}s]", flush=True)

    if args.stats:
        Path(args.stats).parent.mkdir(parents=True, exist_ok=True)
        with open(args.stats, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        print(f"\nWrote stats to {args.stats}")

    manifest = write_manifest(out, "curated", lineage_dir=lineage_dir)
    print()
    print_manifest_summary(manifest)


if __name__ == "__main__":
    main()
