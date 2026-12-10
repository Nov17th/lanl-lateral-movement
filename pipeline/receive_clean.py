#!/usr/bin/env python3
"""Receive supplied TV3 partitions, verify them, and import them into HDFS.

Read {Drive file ID: authenticated download reference} JSON from stdin. References
are never saved or logged. --evict-staging deletes only files created by this run,
and only after validation, HDFS read-back and durable receipt recording succeed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import urllib.parse
import urllib.request

from load_raw import ROOT, run, hdfs_hash, file_hash
from validate_clean_partition import validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--staging", type=Path, required=True)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--stats", type=Path, default=ROOT / "reports/clean/auth_clean_by_day.csv")
    parser.add_argument("--reserve-gib", type=float, default=3.0)
    parser.add_argument("--evict-staging", action="store_true")
    args = parser.parse_args()
    staging, raw = args.staging.resolve(), args.raw.resolve()
    if any(p == ROOT or ROOT in p.parents for p in (staging, raw)) \
            or staging == raw or staging in raw.parents or raw in staging.parents:
        parser.error("Raw and clean staging must be separate directories outside Git")
    if args.reserve_gib < 1:
        parser.error("Reserve at least 1 GiB of host disk")
    references = json.load(sys.stdin)
    inventory = json.loads(args.manifest.read_text())["files"]
    if len(inventory) != 58 or {f["day"] for f in inventory} != set(range(1, 59)):
        parser.error("The clean manifest must cover all 58 days exactly once")
    selected = [f for f in inventory if f["id"] in references]
    if len(selected) != len(references):
        parser.error("Unknown or duplicate download references")
    with args.stats.open(newline="") as stream:
        stats = {int(row["day"]): row for row in csv.DictReader(stream)}
    receipt_path = args.manifest.parent / "clean-import-receipts.json"
    receipts = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    for f in inventory:
        prior = receipts.get(f["path"])
        if prior and (prior["id"] != f["id"] or prior["sha256"] != f["sha256"]):
            parser.error("The source snapshot changed; inspect previous clean receipts first")
    pending_bytes = sum(f["size"] for f in inventory if f["path"] not in receipts)
    reserve = int(args.reserve_gib * 1024**3)
    # Budget for both replicas of all pending files and this batch's host staging.
    required = 2 * pending_bytes + sum(f["size"] for f in selected) + reserve
    if shutil.disk_usage(staging).free < required:
        raise RuntimeError("Insufficient disk for remaining clean replicas plus the reserved free space")
    temp = args.manifest.parent / "clean-validation-tmp"
    temp.mkdir(exist_ok=True)
    run("dfs", "-mkdir", "-p", "/lanl/clean/auth", *[
        "/lanl/clean/auth/day=" + str(f["day"]) for f in selected])
    listing = run("dfs", "-ls", "-R", "/lanl/clean")
    existing = {}
    for line in listing.splitlines():
        p = line.split(None, 7)
        if len(p) == 8 and p[0].startswith("-"):
            existing[p[7]] = int(p[4])
    unexpected = set(existing) - {"/lanl/clean/" + f["path"] for f in inventory}
    if unexpected:
        raise RuntimeError("Unexpected clean files require inspection: " + str(sorted(unexpected)))

    def receive(item):
        local = (staging / item["path"]).resolve()
        if staging not in local.parents or item["source"] != "auth":
            raise ValueError("Invalid clean manifest path")
        local.parent.mkdir(parents=True, exist_ok=True)
        created = not local.exists()
        if created:
            url = references[item["id"]]
            if urllib.parse.urlparse(url).scheme != "https":
                raise ValueError("Download reference must use HTTPS")
            part = local.with_name(local.name + ".part")
            try:
                with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as output:
                    shutil.copyfileobj(response, output, 1024 * 1024)
                if part.stat().st_size != item["size"] or file_hash(part) != item["sha256"]:
                    raise ValueError("Drive size/checksum mismatch")
                part.replace(local)
            except Exception as error:
                part.unlink(missing_ok=True)
                # Some network exceptions include the complete signed URL.
                raise RuntimeError(f"Download day {item['day']} failed: {type(error).__name__}") from None
        if local.stat().st_size != item["size"] or file_hash(local) != item["sha256"]:
            raise ValueError(f"Local clean day {item['day']} differs from the Drive checksum")
        qc = validate(local, raw, item["day"], stats[item["day"]], temp / str(item["day"]))
        remote = "/lanl/clean/" + item["path"]
        if remote in existing:
            if existing[remote] != item["size"]:
                raise ValueError("Existing HDFS clean file differs in size: " + remote)
        else:
            run("dfs", "-put", "/input/clean/" + item["path"], remote)
        if hdfs_hash(remote) != item["sha256"]:
            raise ValueError(f"HDFS clean day {item['day']} read-back checksum mismatch")
        return item, local, created, {"id": item["id"], "day": item["day"], "path": item["path"],
               "size": item["size"], "sha256": item["sha256"], "readback_verified": True,
               "checked_at": datetime.now(timezone.utc).isoformat(), "qc": qc}

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(receive, f) for f in selected]
        for future in as_completed(futures):
            item, local, created, receipt = future.result()
            receipts[item["path"]] = receipt
            temporary = receipt_path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(receipts, indent=2) + "\n")
            temporary.replace(receipt_path)
            if args.evict_staging and created:
                local.unlink()
                local.parent.rmdir()
            print(f"PASS clean day {item['day']}: {receipt['qc']['rows']:,} rows; Drive/HDFS SHA-256 match", flush=True)
    print(f"Verified clean partitions: {len(receipts)}/58; free disk: {shutil.disk_usage(staging).free/1024**3:.2f} GiB")


if __name__ == "__main__":
    main()
