#!/usr/bin/env python3
"""Measure concurrent DuckDB refreshes on the real 58-day V9 input snapshot."""

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

import pandas as pd
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.tv2_common import input_files, result_hash


def installed_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def stop_tree(process):
    try:
        family = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        family = []
    for child in reversed(family):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    if process.poll() is None:
        process.terminate()
    _, alive = psutil.wait_procs(family, timeout=2)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def rss_tree(process):
    try:
        parent = psutil.Process(process.pid)
        family = [parent, *parent.children(recursive=True)]
    except psutil.NoSuchProcess:
        return 0
    total = 0
    for member in family:
        try:
            total += member.memory_info().rss
        except psutil.NoSuchProcess:
            pass
    return total


def run_batch(inputs, logs, fanout, repeat, expected, timeout, rss_limit):
    records = []
    workers = []
    env = {**os.environ, "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2",
           "ARROW_NUM_THREADS": "2", "PYSPARK_PYTHON": sys.executable}
    batch_start = time.perf_counter()
    try:
        for index in range(1, fanout + 1):
            name = f"duckdb-c{fanout}-r{repeat}-w{index}"
            result_path = logs / f"{name}.json"
            result_path.unlink(missing_ok=True)
            log = (logs / f"{name}.log").open("wb")
            started = time.perf_counter()
            process = subprocess.Popen(
                [sys.executable, str(ROOT / "analysis/scaling_worker.py"),
                 "--engine", "duckdb", "--inputs", str(inputs), "--days", "58",
                 "--result", str(result_path)],
                stdout=log, stderr=log, env=env, start_new_session=(os.name == "posix"))
            log.close()
            workers.append((process, result_path))
            records.append({"engine": "duckdb", "days": 58, "fanout": fanout,
                            "repeat": repeat, "worker": index, "started": started,
                            "peak_worker_rss_gib": 0.0})
        peak_batch_rss = 0
        stop_reason = None
        while any(p.poll() is None for p, _ in workers):
            total = 0
            for record, (process, _) in zip(records, workers):
                memory = rss_tree(process)
                total += memory
                record["peak_worker_rss_gib"] = max(record["peak_worker_rss_gib"], memory / 1024**3)
                if process.poll() is not None and "finished" not in record:
                    record["finished"] = time.perf_counter()
            peak_batch_rss = max(peak_batch_rss, total)
            if total > rss_limit * 1024**3:
                stop_reason = "batch_memory_limit"
                break
            if time.perf_counter() - batch_start > timeout:
                stop_reason = "batch_timeout"
                break
            time.sleep(0.05)
        if stop_reason:
            for process, _ in workers:
                if process.poll() is None:
                    stop_tree(process)
        for record, (process, result_path) in zip(records, workers):
            process.wait()
            record["finished"] = record.get("finished", time.perf_counter())
            record["wall_seconds"] = record["finished"] - record["started"]
            record["status"] = stop_reason or "ok"
            if stop_reason is None:
                if process.returncode != 0 or not result_path.exists():
                    record["status"] = "error"
                else:
                    result = json.loads(result_path.read_text())
                    record["query_seconds"] = result["query_seconds"]
                    record["result_hash"] = result["result_hash"]
                    if result["result_hash"] != expected:
                        record["status"] = "result_mismatch"
            del record["started"], record["finished"]
            record["batch_seconds"] = time.perf_counter() - batch_start
            record["peak_batch_rss_gib"] = peak_batch_rss / 1024**3
        return records
    except BaseException:
        for process, _ in workers:
            if process.poll() is None:
                stop_tree(process)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--hourly", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fanouts", type=int, nargs="+", default=[1, 2, 4, 8])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--rss-limit-gib", type=float, default=8.0)
    parser.add_argument("--batch-timeout", type=int, default=180)
    args = parser.parse_args()
    if args.out.resolve() == ROOT or ROOT in args.out.resolve().parents:
        parser.error("Keep generated results outside Git")
    if any(n < 1 for n in args.fanouts) or args.repeats < 1 or args.rss_limit_gib < 1:
        parser.error("Fanouts, repeats and memory limit must be positive")
    input_files(args.inputs, 58)
    hourly = pd.read_parquet(args.hourly)
    expected = result_hash([[int(v) for v in row] for row in
                            hourly[["hour_bin", "auth_logons", "flow_count", "flow_bytes"]]
                            .fillna(0).itertuples(index=False, name=None) if any(row[1:])])
    args.out.mkdir(parents=True, exist_ok=True)
    logs = args.out / "capacity-logs"
    logs.mkdir(exist_ok=True)
    jobs = [(n, repeat) for repeat in range(1, args.repeats + 1) for n in args.fanouts]
    random.Random(20261216).shuffle(jobs)
    all_records = []
    for number, (fanout, repeat) in enumerate(jobs, 1):
        records = run_batch(args.inputs.resolve(), logs, fanout, repeat, expected,
                            args.batch_timeout, args.rss_limit_gib)
        all_records.extend(records)
        pd.DataFrame(all_records).to_csv(args.out / "capacity_results.csv", index=False)
        pd.DataFrame(all_records).to_parquet(args.out / "capacity_results.parquet", index=False)
        print(f"{number}/{len(jobs)} fanout={fanout} repeat={repeat}: "
              f"{sum(r['status'] == 'ok' for r in records)}/{fanout} correct; "
              f"batch={max(r['batch_seconds'] for r in records):.2f}s; "
              f"peak={max(r['peak_batch_rss_gib'] for r in records):.2f} GiB", flush=True)
    metadata = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "scope": "Concurrent fresh-process DuckDB refreshes on the same real 58-day snapshot; one physical laptop",
                "fanouts": args.fanouts, "repeats": args.repeats,
                "rss_limit_gib": args.rss_limit_gib, "batch_timeout_seconds": args.batch_timeout,
                "cache": "OS cache uncontrolled; randomized fanout order; shared read-only input files",
                "memory": "50ms sampled sum of worker process trees; shared pages may be counted more than once",
                "expected_result_hash": expected,
                "inputs_sha256": hashlib.sha256((args.inputs / "inputs.json").read_bytes()).hexdigest(),
                "versions": {name: installed_version(name) for name in
                             ["pandas", "duckdb", "pyspark", "pyarrow", "psutil"]},
                "status_counts": pd.Series([r["status"] for r in all_records]).value_counts().to_dict()}
    (args.out / "capacity_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    if any(r["status"] in {"error", "result_mismatch"} for r in all_records):
        raise SystemExit("Worker error or incorrect result; inspect logs")


if __name__ == "__main__":
    main()
