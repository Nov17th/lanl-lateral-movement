#!/usr/bin/env python3
"""Export checksum-pinned auth/flows from shared HDFS for equal local analysis inputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from load_raw import ROOT, HDFS, file_hash


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--metadata-dir", required=True, type=Path)
    p.add_argument("--dest", required=True, type=Path)
    args = p.parse_args()
    dest = args.dest.resolve()
    if dest == ROOT or ROOT in dest.parents:
        p.error("Keep exported Parquet outside Git")
    items = []
    for layer, name in (("raw", "download-receipts.json"), ("clean", "clean-import-receipts.json")):
        receipts = json.loads((args.metadata_dir / name).read_text())
        source = "flows" if layer == "raw" else "auth"
        for path, r in receipts.items():
            if path.startswith(source + "/"):
                items.append({"layer": layer, "path": path, "day": int(path.split("/")[1].split("=")[1]),
                              "size": r["size"], "sha256": r["sha256"]})
    if len(items) != 87:
        p.error("Expected the pinned 58 clean auth and 29 raw flows files")
    dest.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest).free < sum(x["size"] for x in items) + 3 * 1024**3:
        p.error("Not enough disk for export plus 3 GiB reserve")

    def export(item):
        target = dest / item["layer"] / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.stat().st_size != item["size"] or file_hash(target) != item["sha256"]:
                raise ValueError("Existing export differs from receipt: " + item["path"])
            return {**item, "status": "existing_verified"}
        part = target.with_suffix(".parquet.part")
        try:
            with part.open("wb") as output, tempfile.TemporaryFile() as errors:
                command = HDFS + ["dfs", "-cat", "/lanl/" + item["layer"] + "/" + item["path"]]
                proc = subprocess.Popen(command, stdout=output, stderr=errors)
                try:
                    code = proc.wait(timeout=180)
                finally:
                    if proc.poll() is None:
                        proc.kill(); proc.wait()
                if code:
                    errors.seek(0)
                    raise RuntimeError(errors.read().decode(errors="replace")[-2000:])
            if part.stat().st_size != item["size"] or file_hash(part) != item["sha256"]:
                raise ValueError("HDFS export differs from pinned checksum: " + item["path"])
            part.replace(target)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return {**item, "status": "hdfs_export_verified"}

    results = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for job in as_completed([pool.submit(export, item) for item in items]):
            results.append(job.result())
            manifest = {"exported_at": datetime.now(timezone.utc).isoformat(),
                        "source": "hdfs://namenode:9000/lanl", "files": sorted(results, key=lambda x: (x["layer"], x["day"]))}
            temporary = dest / "inputs.json.tmp"
            temporary.write_text(json.dumps(manifest, indent=2) + "\n")
            temporary.replace(dest / "inputs.json")
            if len(results) % 10 == 0 or len(results) == len(items):
                print(f"Verified HDFS exports: {len(results)}/{len(items)}", flush=True)


if __name__ == "__main__":
    main()
