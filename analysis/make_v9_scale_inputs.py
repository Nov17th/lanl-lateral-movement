#!/usr/bin/env python3
"""Materialize projected, time-shifted copies of the real V9 input snapshot."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import duckdb
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]


def literal(value):
    return "'" + Path(value).as_posix().replace("'", "''") + "'"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=4)
    parser.add_argument("--min-free-gib", type=float, default=25.0)
    args = parser.parse_args()
    if args.copies < 1 or args.min_free_gib < 1:
        parser.error("Copies and minimum free disk must be positive")
    source = args.source.resolve()
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        parser.error("Keep generated inputs outside Git")
    if source == out or source in out.parents or out in source.parents:
        parser.error("Output must be separate from source")
    if not (source / "inputs.json").is_file():
        parser.error("Source manifest is missing")
    manifest = json.loads((source / "inputs.json").read_text())
    files = manifest["files"]
    if {r["day"] for r in files if r["layer"] == "clean"} != set(range(1, 59)):
        parser.error("Expected 58 clean-auth source days")
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='2GB'")
    try:
        for copy in range(args.copies):
            for number, record in enumerate(files, 1):
                source_file = source / record["layer"] / record["path"]
                relative = Path(record["path"])
                new_day = record["day"] + 58 * copy
                tail = relative.parts[2:]
                target_relative = Path(relative.parts[0]) / f"day={new_day}" / Path(*tail)
                target = out / record["layer"] / target_relative
                target.parent.mkdir(parents=True, exist_ok=True)
                source_rows = pq.ParquetFile(source_file).metadata.num_rows
                if target.exists():
                    if pq.ParquetFile(target).metadata.num_rows != source_rows:
                        raise RuntimeError(f"Existing copy has wrong row count: {target}")
                else:
                    free_gib = shutil.disk_usage(out).free / 1024**3
                    if free_gib < args.min_free_gib:
                        raise RuntimeError(f"Stopped with {free_gib:.1f} GiB free; reserve is {args.min_free_gib:g} GiB")
                    temp = target.with_name(target.name + ".tmp.parquet")
                    temp.unlink(missing_ok=True)
                    columns = "time + " + str(copy * 58 * 86400) + " AS time, "
                    columns += "auth_orient" if record["layer"] == "clean" else "bytes"
                    query = (f"COPY (SELECT {columns} FROM read_parquet({literal(source_file)}, "
                             f"hive_partitioning=false)) TO {literal(temp)} "
                             "(FORMAT PARQUET, COMPRESSION ZSTD)")
                    con.execute(query)
                    if pq.ParquetFile(temp).metadata.num_rows != source_rows:
                        temp.unlink(missing_ok=True)
                        raise RuntimeError(f"Generated copy has wrong row count: {temp}")
                    temp.replace(target)
                rows.append({"layer": record["layer"], "path": target_relative.as_posix(),
                             "day": new_day, "size": target.stat().st_size,
                             "rows": source_rows, "source_path": record["path"],
                             "copy_index": copy})
            print(f"Completed {copy + 1}/{args.copies} copies; "
                  f"free disk {shutil.disk_usage(out).free / 1024**3:.1f} GiB", flush=True)
    finally:
        con.close()
    result = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "synthetic": True, "copies": args.copies, "cycle_days": 58,
              "method": "Projected columns only; each 58-day snapshot is copied and time-shifted by 58 days",
              "caveat": "Repeated LANL observations are a load test, not new independent days or a forecast of future traffic",
              "source_manifest_sha256": hashlib.sha256((source / "inputs.json").read_bytes()).hexdigest(),
              "files": rows}
    (out / "inputs.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"Wrote {len(rows)} input files, {sum(r['rows'] for r in rows):,} logical rows, "
          f"{sum(r['size'] for r in rows) / 1024**3:.2f} GiB compressed", flush=True)


if __name__ == "__main__":
    main()
