#!/usr/bin/env python3
"""Inventory of the clean proc layer for the HDFS import: one manifest entry and one expected-count row per day.

Writes clean-proc-manifest.json (per day: path relative to the clean root, size, sha256, rows, hosts) and
clean_proc_by_day.csv (day, rows, hosts). Every sha256 must match reports/tv6/clean_proc/manifest.json, so the
files handed over are the ones pipeline/run_clean_proc.py reported.

    python -I pipeline/make_proc_handoff.py --data "${LANL_DATA:-$LANL_OUT}"        # writes reports/tv6/handoff/
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True, help="data root holding clean/proc/day=N/")
    ap.add_argument("--out", default=str(REPO / "reports" / "tv6" / "handoff"))
    args = ap.parse_args()
    clean_root = Path(args.data) / "clean"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    clean_manifest = json.loads((REPO / "reports" / "tv6" / "clean_proc" / "manifest.json").read_text())
    expected_sha = {Path(f["path"]).parent.name: f["sha256"] for f in clean_manifest["outputs"]["proc_clean"]}

    con = duckdb.connect()
    files, bad = [], []
    for day in range(1, 59):
        f = clean_root / "proc" / f"day={day}" / "data_0.parquet"
        if not f.is_file():
            bad.append(f"day {day}: missing {f}")
            continue
        digest = sha256(f)
        if expected_sha.get(f"day={day}") != digest:
            bad.append(f"day {day}: sha256 differs from manifest.json")
        rows, hosts = con.execute(
            "SELECT count(*), count(DISTINCT comp) FROM read_parquet(?, hive_partitioning = false)", [str(f)]).fetchall()[0]
        files.append({"day": day, "path": f"proc/day={day}/data_0.parquet", "size": f.stat().st_size,
                      "sha256": digest, "rows": int(rows), "hosts": int(hosts)})
    schema = [(r[0], r[1]) for r in con.execute(
        "DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning = false)",
        [str(clean_root / "proc" / "day=1" / "data_0.parquet")]).fetchall()]
    if bad:
        print("\n".join(bad))
        return 1

    manifest = {
        "layer": "clean", "source": "proc", "prepared_by": "TV6", "storage_owner": "TV2",
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hdfs_path": "/lanl/clean/proc/day=N/data_0.parquet",
        "grain": "one process Start event", "upstream": "raw.proc (checks/lanl_check.py convert --only proc)",
        "build_code": "pipeline/run_clean_proc.py + pipeline/clean/proc_01_start_only.sql",
        "rule": "keep Start rows only (End rows dropped: 90,202,525); add acct_kind "
                "(user/machine/service); day comes from the folder name, not a column",
        "schema": [{"name": n, "type": t} for n, t in schema],
        "files": files,
        "rows_total": sum(f["rows"] for f in files), "bytes_total": sum(f["size"] for f in files),
    }
    (out / "clean-proc-manifest.json").write_text(json.dumps(manifest, indent=1))
    with open(out / "clean_proc_by_day.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "rows", "hosts"])
        w.writerows([[f["day"], f["rows"], f["hosts"]] for f in files])
    print(f"{len(files)} files, {manifest['rows_total']:,} rows, {manifest['bytes_total']:,} bytes; "
          f"sha256 match manifest.json on all days -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
