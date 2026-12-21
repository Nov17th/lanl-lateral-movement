#!/usr/bin/env python3
"""Run the auth cleaning steps (pipeline/clean/auth_*.sql) with DuckDB, one day at a time, and write the clean layer.

    python pipeline/run_clean_auth.py --out <LANL_OUT> [--memory-limit 14GB] [--days 1-5] [--stats stats.csv]

Reads   <out>/auth/day=N/*.parquet          (raw layer, read only)
Writes  <out>/clean/auth/day=N/*.parquet    (clean layer)

Each step file creates a view named after the file, built on the previous one. For every day the runner executes
them in file-name order, counts the rows after each step (material for the iteration log), then writes the last
view. One day at a time keeps memory low: a day is about 15-30 million rows.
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit; use 14GB on a 16 GB machine")
    ap.add_argument("--days", help="days to run, e.g. 1-5 or 1,7,10-12 (default: every day found)")
    ap.add_argument("--stats", help="write per-day row counts to this CSV file")
    ap.add_argument("--manifest-only", action="store_true",
                    help="write the clean manifest for existing data without rebuilding")
    ap.add_argument("--lineage-dir", default=str(DEFAULT_LINEAGE_DIR),
                    help="directory for counts-only manifest copy (default: reports/lineage)")
    ap.add_argument("--no-lineage-copy", action="store_true", help="skip writing reports/lineage copy")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    lineage_dir = None if args.no_lineage_copy else args.lineage_dir

    if args.manifest_only:
        manifest = write_manifest(out, "clean", lineage_dir=lineage_dir)
        print_manifest_summary(manifest)
        return

    available = sorted(int(m.group(1)) for p in (out / "auth").glob("day=*")
                       if (m := re.fullmatch(r"day=(\d+)", p.name)))
    days = parse_days(args.days, available)
    if not days:
        sys.exit(f"No auth/day=N folders found in {out}")
    steps = sorted((HERE / "clean").glob("auth_*.sql"))

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    (out / "clean").mkdir(parents=True, exist_ok=True)

    def one(query):
        return con.execute(query).fetchone()

    names = ["raw"] + [s.stem.removeprefix("auth_") for s in steps]
    header = ["day", *[f"rows_{n}" for n in names], "raw_logon", "raw_logon_missing", "clean_logon", "clean_logon_missing"]
    rows = []
    print(f"{len(days)} day(s), {len(steps)} steps")
    for day in days:
        t0 = time.time()
        raw_glob = out / "auth" / f"day={day}" / "*.parquet"
        # The day column is not stored inside the files; it comes from the folder name (day=N).
        con.execute(f"CREATE OR REPLACE VIEW auth_raw AS "
                    f"SELECT * FROM read_parquet('{sql_path(raw_glob)}', hive_partitioning=true)")
        counts = [one("SELECT count(*) FROM auth_raw")[0]]
        for step in steps:
            con.execute(step.read_text(encoding="utf-8"))
            counts.append(one(f"SELECT count(*) FROM {step.stem}")[0])
        last = steps[-1].stem
        # LogOn rows with "?" in auth_type or logon_type = truly missing; before and after the human filter.
        raw_logon = one("SELECT count(*), count(*) FILTER (WHERE auth_type='?' OR logon_type='?') "
                        "FROM auth_raw WHERE auth_orient='LogOn'")
        clean_logon = one(f"SELECT count(*), count(*) FILTER (WHERE auth_type='?' OR logon_type='?') "
                          f"FROM {last} WHERE auth_orient='LogOn'")
        target = out / "clean" / "auth"
        con.execute(f"COPY (SELECT * FROM {last}) TO '{sql_path(target)}' "
                    f"(FORMAT parquet, PARTITION_BY (day), WRITE_PARTITION_COLUMNS true, OVERWRITE_OR_IGNORE true)")
        rows.append([day, *counts, *raw_logon, *clean_logon])
        print(f"day {day:>2}: raw {counts[0]:>11,} -> clean {counts[-1]:>11,} "
              f"({100 * counts[-1] / counts[0]:.1f}%)  [{time.time() - t0:.0f}s]", flush=True)

    totals = [sum(r[i] for r in rows) for i in range(1, len(header))]
    print("\nTOTAL over", len(days), "day(s)")
    for n, v, prev in zip(names, totals[:len(names)], [None] + totals[:len(names) - 1]):
        extra = "" if prev is None else f"  ({v - prev:+,})"
        print(f"  {n:<22}{v:>15,}{extra}")
    rl, rlm, cl, clm = totals[len(names):]
    print(f"  LogOn rows (raw)       {rl:>15,}   with '?': {rlm:,} ({100 * rlm / rl:.3f}%)")
    print(f"  LogOn rows (clean)     {cl:>15,}   with '?': {clm:,} ({100 * clm / max(cl, 1):.3f}%)")
    if args.stats:
        Path(args.stats).parent.mkdir(parents=True, exist_ok=True)
        with open(args.stats, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        print(f"\nWrote stats to {args.stats}")

    manifest = write_manifest(out, "clean", lineage_dir=lineage_dir)
    print()
    print_manifest_summary(manifest)


if __name__ == "__main__":
    main()
