#!/usr/bin/env python3
"""Materialize Drive connector download references; never log signed URLs.

Read a JSON {file_id: download_url} mapping from stdin. The inventory contains
only metadata, and comes from listing the user-supplied Drive folder.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import sys
import urllib.parse
import urllib.request


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parquet_envelope(path):
    with path.open("rb") as stream:
        first = stream.read(4)
        stream.seek(-4, 2)
        return first == b"PAR1" and stream.read(4) == b"PAR1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    root = args.out.resolve()
    repo = Path(__file__).resolve().parents[1]
    if root == repo or repo in root.parents:
        parser.error("Keep all data outside the Git repository")
    references = json.load(sys.stdin)
    inventory = json.loads(args.manifest.read_text())["files"]
    selected = [item for item in inventory if item["id"] in references]
    if len(selected) != len(references):
        parser.error("Each supplied reference must match exactly one inventory file")
    receipts_path = args.manifest.parent / "download-receipts.json"
    receipts = json.loads(receipts_path.read_text()) if receipts_path.exists() else {}

    def download(item):
        relative = Path(item["path"])
        target = (root / relative).resolve()
        if relative.is_absolute() or root not in target.parents:
            raise ValueError("Unsafe inventory path")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and target.stat().st_size == item["size"] and parquet_envelope(target):
            digest = sha256(target)
            prior = receipts.get(item["path"])
            if prior and (prior["id"] != item["id"] or prior["size"] != item["size"]
                          or prior["sha256"] != digest):
                raise ValueError("Existing file differs from its download receipt")
            return item, digest, "existing"
        url = references[item["id"]]
        if urllib.parse.urlparse(url).scheme != "https":
            raise ValueError("Download reference must use HTTPS")
        temporary = target.with_name(target.name + ".part")
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as stream:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    stream.write(chunk)
                    digest.update(chunk)
            if temporary.stat().st_size != item["size"] or not parquet_envelope(temporary):
                raise ValueError("Size or Parquet envelope mismatch")
            temporary.replace(target)
            return item, digest.hexdigest(), "downloaded"
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    errors = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 8))) as pool:
        futures = {pool.submit(download, item): item for item in selected}
        for future in as_completed(futures):
            item = futures[future]
            try:
                item, digest, status = future.result()
                receipts[item["path"]] = {"id": item["id"], "size": item["size"], "sha256": digest}
                print(f"{status}: {item['path']} ({item['size']} bytes)", flush=True)
            except Exception as error:
                # Exception messages may contain a signed URL. Print the type only.
                print(f"FAILED: {item['path']}: {type(error).__name__}", file=sys.stderr, flush=True)
                errors.append(item["path"])
    temporary = receipts_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(receipts, indent=2) + "\n")
    temporary.replace(receipts_path)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
