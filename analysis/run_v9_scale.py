#!/usr/bin/env python3
"""Measure the V9 query on materialized, time-shifted LANL load-test copies."""

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import time

import pandas as pd
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.tv2_common import input_files, result_hash
from analysis.run_v9_capacity import rss_tree, stop_tree


def installed_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def expected_hash(hourly, copies):
    base = [[int(v) for v in row] for row in
            hourly[["hour_bin", "auth_logons", "flow_count", "flow_bytes"]]
            .fillna(0).itertuples(index=False, name=None) if any(row[1:])]
    return result_hash([[hour + 58 * 24 * copy, auth, flow, size]
                        for copy in range(copies)
                        for hour, auth, flow, size in base])


def one_run(inputs, logs, engine, copies, repeat, expected, inventory, timeout, rss_limit,
            duckdb_threads, duckdb_memory_gib, duckdb_temp_gib):
    name = f"{engine}-x{copies}-r{repeat}"
    result_path = logs / f"{name}.json"
    result_path.unlink(missing_ok=True)
    env = {**os.environ, "SPARK_LOCAL_IP": "127.0.0.1", "OMP_NUM_THREADS": "2",
           "OPENBLAS_NUM_THREADS": "2", "ARROW_NUM_THREADS": "2", "PYSPARK_PYTHON": sys.executable}
    started = time.perf_counter()
    peak = 0
    status = "ok"
    with (logs / f"{name}.log").open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "analysis/scaling_worker.py"),
             "--engine", engine, "--inputs", str(inputs), "--days", str(58 * copies),
             "--result", str(result_path), "--duckdb-threads", str(duckdb_threads),
             "--duckdb-memory-gib", str(duckdb_memory_gib),
             "--duckdb-temp-gib", str(duckdb_temp_gib)],
            stdout=log, stderr=log, env=env, start_new_session=(os.name == "posix"))
        try:
            while process.poll() is None:
                peak = max(peak, rss_tree(process))
                if peak > rss_limit * 1024**3:
                    status = "memory_limit"
                    stop_tree(process)
                    break
                if time.perf_counter() - started > timeout:
                    status = "timeout"
                    stop_tree(process)
                    break
                time.sleep(0.1)
        except BaseException:
            stop_tree(process)
            raise
    process.wait()
    row = {"engine": "spark-local[2]" if engine == "spark" else engine,
           "copies": copies, "logical_days": 58 * copies, "repeat": repeat,
           "status": status, "wall_seconds": time.perf_counter() - started,
           "peak_process_tree_rss_gib": peak / 1024**3, **inventory}
    if status == "ok":
        if process.returncode != 0 or not result_path.exists():
            row["status"] = "error"
        else:
            result = json.loads(result_path.read_text())
            row.update({key: result[key] for key in ("engine_init_seconds", "query_seconds", "result_hash")})
            if result["result_hash"] != expected:
                row["status"] = "result_mismatch"
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--hourly", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--copies", type=int, nargs="+", default=[1, 2, 4, 8])
    parser.add_argument("--engines", nargs="+", choices=["duckdb", "spark"], default=["duckdb", "spark"])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--rss-limit-gib", type=float, default=4.0)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--duckdb-threads", type=int, default=2)
    parser.add_argument("--duckdb-memory-gib", type=int, default=1)
    parser.add_argument("--duckdb-temp-gib", type=int, default=1)
    args = parser.parse_args()
    if args.out.resolve() == ROOT or ROOT in args.out.resolve().parents:
        parser.error("Keep generated results outside Git")
    if any(n < 1 for n in args.copies) or min(args.repeats, args.rss_limit_gib,
            args.duckdb_threads, args.duckdb_memory_gib, args.duckdb_temp_gib) < 1:
        parser.error("Copies, repeats and memory limits must be positive")
    inputs = args.inputs.resolve()
    manifest = json.loads((inputs / "inputs.json").read_text())
    if not manifest.get("synthetic") or manifest.get("cycle_days") != 58:
        parser.error("This runner requires the explicitly labelled V9 load-test manifest")
    if max(args.copies) > manifest["copies"]:
        parser.error("Requested more copies than the materialized manifest contains")
    hourly = pd.read_parquet(args.hourly)
    expectations = {n: expected_hash(hourly, n) for n in args.copies}
    inventories = {}
    for n in args.copies:
        _, _, selected = input_files(inputs, 58 * n)
        inventories[n] = {"input_rows": sum(r["rows"] for r in selected),
                          "input_bytes": sum(r["size"] for r in selected),
                          "input_files": len(selected)}
    args.out.mkdir(parents=True, exist_ok=True)
    logs = args.out / "scale-logs"
    logs.mkdir(exist_ok=True)
    jobs = [(engine, n, repeat) for repeat in range(1, args.repeats + 1)
            for n in args.copies for engine in args.engines]
    random.Random(20261216).shuffle(jobs)
    rows = []
    for number, (engine, copies, repeat) in enumerate(jobs, 1):
        row = one_run(inputs, logs, engine, copies, repeat, expectations[copies],
                      inventories[copies], args.timeout, args.rss_limit_gib,
                      args.duckdb_threads, args.duckdb_memory_gib, args.duckdb_temp_gib)
        rows.append(row)
        pd.DataFrame(rows).to_csv(args.out / "scale_results.csv", index=False)
        pd.DataFrame(rows).to_parquet(args.out / "scale_results.parquet", index=False)
        print(f"{number}/{len(jobs)} {engine} x{copies} r{repeat}: {row['status']}; "
              f"{row['wall_seconds']:.2f}s; peak {row['peak_process_tree_rss_gib']:.2f} GiB", flush=True)
    metadata = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "scope": "One physical machine; Spark local[2] if selected, not a multi-host cluster",
                "machine": platform.machine(), "os": platform.platform(),
                "python": platform.python_version(),
                "physical_ram_gib": psutil.virtual_memory().total / 1024**3,
                "cpu_count_logical": psutil.cpu_count(),
                "synthetic": True, "copies": args.copies, "repeats": args.repeats,
                "method": manifest["method"], "caveat": manifest["caveat"],
                "projected_columns": "auth: time, auth_orient; flows: time, bytes",
                "rss_limit_gib": args.rss_limit_gib, "timeout_seconds": args.timeout,
                "duckdb_settings": {"threads": args.duckdb_threads,
                                    "memory_limit_gib": args.duckdb_memory_gib,
                                    "temp_limit_gib": args.duckdb_temp_gib},
                "cache": "OS cache uncontrolled; randomized job order; fresh process per run",
                "memory": "100ms sampled process-tree RSS; shared pages may be counted more than once",
                "inputs_sha256": hashlib.sha256((inputs / "inputs.json").read_bytes()).hexdigest(),
                "versions": {name: installed_version(name) for name in
                             ["pandas", "duckdb", "pyspark", "pyarrow", "psutil"]},
                "status_counts": pd.Series([r["status"] for r in rows]).value_counts().to_dict()}
    (args.out / "scale_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    if any(r["status"] in {"error", "result_mismatch"} for r in rows):
        raise SystemExit("Worker error or incorrect result; inspect logs")


if __name__ == "__main__":
    main()
