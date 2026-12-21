#!/usr/bin/env python3
"""Acceptance checks for the clean proc partitions, to run before and after the HDFS import.

One day at a time with bounded memory, compared with raw proc (clean = raw Start rows + acct_kind, no start_end).
Per day:
  C1 size and sha256 equal clean-proc-manifest.json
  C2 schema: time BIGINT, comp, user, proc, acct_kind VARCHAR (day comes from the folder name)
  C3 no NULL or empty value; acct_kind in (user, machine, service)
  C4 every time belongs to the folder's day: (time - 1) // 86400 + 1 = day
  C5 rows = manifest rows = raw Start rows of that day; hosts = raw hosts with a Start that day
  C6 the multiset (time, comp, user, proc) equals raw's Start rows (nothing changed, nothing added)
Exit code 1 on any failure. Needs only duckdb.

    python validate_clean_proc.py --manifest clean-proc-manifest.json --clean-root <dir with proc/day=N/> \
        --raw-root <dir with raw proc/day=N/> [--days 1-58] [--temp-dir DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import duckdb

SCHEMA = [("time", "BIGINT"), ("comp", "VARCHAR"), ("user", "VARCHAR"), ("proc", "VARCHAR"), ("acct_kind", "VARCHAR")]
KINDS = ("user", "machine", "service")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def q(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def validate_day(item: dict, clean_root: Path, raw_root: Path, temp: Path) -> list[str]:
    day = int(item["day"])
    clean = clean_root / item["path"]
    raw = raw_root / "proc" / f"day={day}" / "data_0.parquet"
    errs = []
    if not clean.is_file():
        return [f"C1 missing {clean}"]
    if not raw.is_file():
        return [f"C5 missing raw partition {raw}"]
    if clean.stat().st_size != item["size"] or sha256(clean) != item["sha256"]:
        errs.append("C1 size/sha256 differ from the manifest")
    with duckdb.connect() as con:
        con.execute("SET memory_limit = '1GB'")
        con.execute("SET threads = 2")
        con.execute(f"SET temp_directory = {q(temp)}")
        con.execute(f"CREATE VIEW c AS SELECT * FROM read_parquet({q(clean)}, hive_partitioning = false)")
        con.execute(f"CREATE VIEW r AS SELECT * FROM read_parquet({q(raw)}, hive_partitioning = false) "
                    "WHERE start_end = 'Start'")
        schema = [(n, t) for n, t, *_ in con.execute("DESCRIBE c").fetchall()]
        if schema != SCHEMA:
            return errs + [f"C2 schema {schema}"]
        bad = con.execute(f"""SELECT
            count(*) FILTER (WHERE time IS NULL OR comp IS NULL OR "user" IS NULL OR proc IS NULL OR acct_kind IS NULL
                             OR comp = '' OR "user" = '' OR proc = ''),
            count(*) FILTER (WHERE acct_kind NOT IN {KINDS}),
            count(*) FILTER (WHERE (time - 1) // 86400 + 1 <> {day}),
            count(*), count(DISTINCT comp) FROM c""").fetchall()[0]
        if bad[0]:
            errs.append(f"C3 {bad[0]} NULL/empty values")
        if bad[1]:
            errs.append(f"C3 {bad[1]} rows with acct_kind outside {KINDS}")
        if bad[2]:
            errs.append(f"C4 {bad[2]} rows outside day {day}")
        raw_rows, raw_hosts = con.execute("SELECT count(*), count(DISTINCT comp) FROM r").fetchall()[0]
        if not (bad[3] == item["rows"] == raw_rows) or bad[4] != raw_hosts:
            errs.append(f"C5 rows clean {bad[3]:,} / manifest {item['rows']:,} / raw Start {raw_rows:,}; "
                        f"hosts clean {bad[4]:,} / raw {raw_hosts:,}")
        diff = con.execute("""SELECT
            (SELECT count(*) FROM (SELECT time, comp, "user", proc FROM c EXCEPT ALL SELECT time, comp, "user", proc FROM r)),
            (SELECT count(*) FROM (SELECT time, comp, "user", proc FROM r EXCEPT ALL SELECT time, comp, "user", proc FROM c))
            """).fetchall()[0]
        if diff != (0, 0):
            errs.append(f"C6 rows only in clean {diff[0]:,}, only in raw Start {diff[1]:,}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--clean-root", type=Path, required=True)
    ap.add_argument("--raw-root", type=Path, required=True)
    ap.add_argument("--days", default="1-58", help="e.g. 1-58 or 3,9,13")
    ap.add_argument("--temp-dir", type=Path)
    args = ap.parse_args()
    m = json.loads(args.manifest.read_text())
    files = m["files"]
    if len(files) != 58 or {f["day"] for f in files} != set(range(1, 59)):
        print("FAIL: the manifest must cover days 1-58 exactly once")
        return 1
    if "-" in args.days:
        lo, hi = (int(x) for x in args.days.split("-"))
        days = set(range(lo, hi + 1))
    else:
        days = {int(x) for x in args.days.split(",")}
    temp = args.temp_dir or Path(tempfile.mkdtemp(prefix="clean_proc_check_"))
    failed = 0
    rows = 0
    for item in sorted(files, key=lambda f: f["day"]):
        if item["day"] not in days:
            continue
        errs = validate_day(item, args.clean_root, args.raw_root, temp)
        rows += item["rows"]
        print(f"day {item['day']:>2}: {'PASS' if not errs else 'FAIL'} {item['rows']:>11,} rows" +
              ("" if not errs else "  " + "; ".join(errs)))
        failed += bool(errs)
    print(f"{len(days) - failed}/{len(days)} days PASS, {rows:,} rows checked")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
