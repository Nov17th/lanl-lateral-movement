#!/usr/bin/env python3
"""Load inventoried Parquet into HDFS and verify read-back SHA-256 checksums."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import duckdb


ROOT = Path(__file__).resolve().parents[1]
HDFS = [str(ROOT / "infra/hdfs"), "exec", "-T", "-e",
        "HADOOP_HEAPSIZE_MAX=192", "namenode", "hdfs"]


def run(*arguments):
    result = subprocess.run(HDFS + list(arguments), capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:] or result.stdout[-2000:])
    return result.stdout


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hdfs_hash(path):
    digest = hashlib.sha256()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(HDFS + ["dfs", "-cat", path], stdout=subprocess.PIPE, stderr=errors)
        try:
            for chunk in iter(lambda: process.stdout.read(1024 * 1024), b""):
                digest.update(chunk)
            if process.wait(timeout=180):
                errors.seek(0)
                raise RuntimeError(errors.read().decode(errors="replace")[-2000:])
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait()
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=os.environ.get("LANL_OUT"))
    parser.add_argument("--sources", nargs="+")
    parser.add_argument("--days", nargs="+", type=int)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--seal", action="store_true", help="Make raw files 444 and directories 555")
    args = parser.parse_args()
    if args.out is None:
        parser.error("Set LANL_OUT or pass --out")
    raw = args.out.resolve()
    if raw == ROOT or ROOT in raw.parents:
        parser.error("Data must stay outside the repository")
    inventory = json.loads(args.manifest.read_text())["files"]
    receipts = json.loads((args.manifest.parent / "download-receipts.json").read_text())
    selected = [f for f in inventory if (not args.sources or f["source"] in args.sources)
                and (not args.days or f["day"] in args.days)]
    if not selected:
        parser.error("No files match the selection")
    if args.seal and len(selected) != len(inventory):
        parser.error("Seal only after selecting the complete inventory")

    # Validate every selected file before changing HDFS. count(*) uses Parquet metadata.
    checked = []
    with duckdb.connect() as con:
        for item in selected:
            local = (raw / item["path"]).resolve()
            if raw not in local.parents or not local.is_file() or local.stat().st_size != item["size"]:
                raise ValueError(f"Missing or invalid input: {item['path']}")
            digest = file_hash(local)
            receipt = receipts.get(item["path"])
            if not receipt or receipt.get("id") != item["id"] or receipt.get("size") != item["size"] \
                    or receipt.get("sha256") != digest:
                raise ValueError(f"Input differs from its download receipt: {item['path']}")
            rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(local)]).fetchone()[0]
            checked.append({**item, "rows": rows, "sha256": digest})

    run("dfs", "-mkdir", "-p", "/lanl/raw", "/lanl/clean")
    listing = run("dfs", "-ls", "-R", "/lanl/raw")
    existing = {}
    for line in listing.splitlines():
        parts = line.split(None, 7)
        if len(parts) == 8 and parts[0].startswith("-"):
            existing[parts[7]] = int(parts[4])
    unexpected = set(existing) - {"/lanl/raw/" + f["path"] for f in inventory}
    if unexpected:
        raise ValueError("Unexpected files in HDFS raw; inspect before continuing: " + str(sorted(unexpected)))
    parents = sorted({str(Path("/lanl/raw") / Path(item["path"]).parent) for item in checked})
    run("dfs", "-mkdir", "-p", *parents)

    def load(item):
        remote = "/lanl/raw/" + item["path"]
        if remote in existing:
            if existing[remote] != item["size"]:
                raise ValueError("Existing HDFS file differs in size: " + remote)
            status = "existing"
        else:
            run("dfs", "-put", "/input/raw/" + item["path"], remote)
            status = "uploaded"
        if hdfs_hash(remote) != item["sha256"]:
            raise ValueError("HDFS read-back checksum mismatch: " + remote)
        print(f"verified ({status}): {item['path']}", flush=True)
        return {"path": item["path"], "size": item["size"], "rows": item["rows"],
                "sha256": item["sha256"], "readback_verified": True, "status": status}

    results = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 2))) as pool:
        futures = [pool.submit(load, item) for item in checked]
        for future in as_completed(futures):
            results.append(future.result())
    if args.seal:
        # The administrative HDFS user can deliberately change these permissions later.
        run("dfs", "-chmod", "-R", "a-w", "/lanl/raw")
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "files": len(results),
              "bytes": sum(f["size"] for f in results), "rows": sum(f["rows"] for f in results),
              "sealed": args.seal, "results": sorted(results, key=lambda f: f["path"])}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"PASS: {report['files']} files, {report['bytes']} bytes; all HDFS read-back hashes match")


if __name__ == "__main__":
    main()
