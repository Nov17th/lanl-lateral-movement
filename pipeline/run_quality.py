#!/usr/bin/env python3
"""Measure data quality of the raw and clean layers (pipeline/quality/*.sql) and write small CSV files.

    python pipeline/run_quality.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/quality]

Reads   <out>/{auth,flows,dns,proc,redteam}/day=N/*.parquet   (raw layer, read only)
        <out>/clean/auth/day=N/*.parquet                       (clean layer, read only)
Writes  <reports>/rows_by_day.csv              source x day: rows, ratio to a typical day, coverage label
        <reports>/missing_by_column.csv        source x column: NULL, "?" and empty cells
        <reports>/time_vs_day.csv              source: rows whose time does not match their day folder
        <reports>/duplicates_by_day.csv        source x day: rows, rows identical to another row
        <reports>/auth_before_after_by_day.csv auth per day: raw and clean rows, LogOn rows, LogOn rows with a gap
        <reports>/auth_type_before_after.csv   auth_type spelling: raw and clean rows
        <reports>/ids_in_auth.csv              source: machine IDs, and how many also appear in auth
        <reports>/redteam_flow_match.csv       days 1-15: red team steps, and how many have a flow within 5 minutes

The CSV files hold counts only, never rows of the dataset, so they can be committed. Steps 1, 2, 4, 5 and 6 scan a whole
source once; step 3 runs one day at a time to keep memory low. Output is sorted, so a re-run gives identical files.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
STEPS = HERE / "quality"
SOURCES = ["auth", "flows", "dns", "proc", "redteam"]

# table -> ORDER BY, for the CSV written after the steps ran
OUTPUTS = {
    "rows_by_day": "source, day",
    "missing_by_column": "source, column_name",
    "time_vs_day": "source",
    "duplicates_by_day": "source, day",
    "auth_before_after_by_day": "day",
    "auth_type_before_after": "rows_raw DESC, auth_type",
    "ids_in_auth": "source",
    "redteam_flow_match": "days",
}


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
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "quality"), help="folder for the CSV files")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    reports = Path(args.reports)
    for name in SOURCES:
        if not (out / name).is_dir():
            sys.exit(f"No {name}/ folder in {out}")
    if not (out / "clean" / "auth").is_dir():
        sys.exit(f"No clean/auth/ folder in {out}; run pipeline/run_clean_auth.py first")

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    reports.mkdir(parents=True, exist_ok=True)

    # Input views. Raw files do not store day inside; it comes from the folder name (hive partitioning).
    for name in SOURCES:
        glob = sql_path(out / name / "day=*" / "*.parquet")
        con.execute(f"CREATE OR REPLACE VIEW {name}_raw AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true)")
    glob = sql_path(out / "clean" / "auth" / "day=*" / "*.parquet")
    con.execute(f"CREATE OR REPLACE VIEW auth_clean AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true)")
    con.execute("CREATE OR REPLACE TABLE auth_days AS SELECT unnest(range(1, 59)) AS day")

    def run(prefix, label):
        t0 = time.time()
        con.execute(step_file(prefix).read_text(encoding="utf-8"))
        print(f"step {prefix} {label} [{time.time() - t0:.0f}s]", flush=True)

    run("01", "rows_by_day")
    run("02", "missing_by_column, time_vs_day")

    # Step 3: duplicates, one day at a time.
    con.execute("CREATE OR REPLACE TABLE duplicates_by_day (source VARCHAR, day BIGINT, rows BIGINT, dup_rows BIGINT)")
    dup_sql = step_file("03").read_text(encoding="utf-8")
    t0 = time.time()
    for day in range(1, 59):
        con.execute(f"CREATE OR REPLACE TABLE cur_day AS SELECT {day}::BIGINT AS day")
        for name in SOURCES:
            con.execute(f"CREATE OR REPLACE VIEW d_{name} AS SELECT * FROM {name}_raw WHERE day = {day}")
        con.execute(dup_sql)
        if day % 10 == 0:
            print(f"  duplicates: day {day} done [{time.time() - t0:.0f}s]", flush=True)
    print(f"step 03 duplicates_by_day [{time.time() - t0:.0f}s]", flush=True)

    run("04", "auth_before_after_by_day, auth_type_before_after")
    run("05", "ids_in_auth")
    run("06", "redteam_flow_match")

    for table, order in OUTPUTS.items():
        target = reports / f"{table}.csv"
        con.execute(f"COPY (SELECT * FROM {table} ORDER BY {order}) TO '{sql_path(target)}' (HEADER, DELIMITER ',')")
        n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"wrote {target.name}: {n} rows")


if __name__ == "__main__":
    main()
