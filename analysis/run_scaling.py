#!/usr/bin/env python3
"""Q8/V9: fresh-process, equal-input benchmark with bounded memory/time and correctness checks."""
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
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.tv2_common import input_files, result_hash


def stop_tree(process):
    try:
        family = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        family = []
    for child in reversed(family):
        try: child.terminate()
        except psutil.NoSuchProcess: pass
    if process.poll() is None:
        process.terminate()
    _, alive = psutil.wait_procs(family, timeout=2)
    for child in alive:
        try: child.kill()
        except psutil.NoSuchProcess: pass
    try: process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill(); process.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--days", type=int, nargs="+", default=[1, 7, 15, 30, 58])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--rss-limit-gib", type=float, default=3.0)
    p.add_argument("--timeout", type=int, default=180)
    args = p.parse_args()
    if args.out.resolve() == ROOT or ROOT in args.out.resolve().parents:
        p.error("Keep results and worker logs outside Git")
    if any(d not in range(1, 59) for d in args.days) or args.repeats < 1 or args.rss_limit_gib < 1:
        p.error("Use positive repeats and day prefixes within 1..58")
    out = args.out;out.mkdir(parents=True, exist_ok=True)
    logs = out / "scaling-logs";logs.mkdir(exist_ok=True)
    hourly = pd.read_parquet(out / "network_hourly.parquet")
    expectations = {}
    for days in args.days:
        subset = hourly.loc[hourly.day <= days, ["hour_bin", "auth_logons", "flow_count", "flow_bytes"]].fillna(0)
        expectations[days] = result_hash([[int(x) for x in row] for row in subset.itertuples(index=False, name=None)
                                        if any(row[1:])])
    jobs = [(engine, day, rep) for rep in range(1, args.repeats + 1)
            for day in args.days for engine in ("pandas", "duckdb", "spark")]
    random.Random(20261214).shuffle(jobs)
    inventory = {}
    for day in args.days:
        auth, flows, selected = input_files(args.inputs, day)
        inventory[day] = {"input_bytes": sum(r["size"] for r in selected), "input_files": len(selected),
                          "input_rows": sum(pq.ParquetFile(f).metadata.num_rows for f in auth + flows)}
    env = {**os.environ, "SPARK_LOCAL_IP": "127.0.0.1", "OMP_NUM_THREADS": "2",
           "OPENBLAS_NUM_THREADS": "2", "ARROW_NUM_THREADS": "2", "PYSPARK_PYTHON": sys.executable}
    results = []
    for engine, day, rep in jobs:
        name = f"{engine}-{day}-{rep}"
        result_path = logs / (name + ".json")
        result_path.unlink(missing_ok=True)
        started = time.perf_counter();peak = 0;status = "ok"
        with (logs / (name + ".log")).open("wb") as log:
            command = [sys.executable, str(ROOT / "analysis/scaling_worker.py"), "--engine", engine,
                       "--inputs", str(args.inputs.resolve()), "--days", str(day), "--result", str(result_path.resolve())]
            process = subprocess.Popen(command, stdout=log, stderr=log, env=env, start_new_session=True)
            parent = psutil.Process(process.pid)
            try:
                while process.poll() is None:
                    memory = 0
                    try:
                        family = [parent] + parent.children(recursive=True)
                    except psutil.NoSuchProcess:
                        break
                    for proc in family:
                        try: memory += proc.memory_info().rss
                        except psutil.NoSuchProcess: pass
                    peak = max(peak, memory)
                    if memory > args.rss_limit_gib * 1024**3:
                        status = "memory_limit";stop_tree(process);break
                    if time.perf_counter() - started > args.timeout:
                        status = "timeout";stop_tree(process);break
                    time.sleep(.1)
            except BaseException:
                stop_tree(process)
                raise
        elapsed = time.perf_counter() - started
        item = {"engine": engine, "days": day, "repeat": rep, "status": status,
                "wall_seconds": elapsed, "peak_process_tree_rss_gib": peak / 1024**3, **inventory[day]}
        if status == "ok":
            if process.returncode != 0 or not result_path.exists():
                item["status"] = "error"
            else:
                data = json.loads(result_path.read_text())
                item.update({k: v for k, v in data.items() if k != "details"})
                item["status"] = "ok" if data["result_hash"] == expectations[day] else "result_mismatch"
        results.append(item)
        pd.DataFrame(results).to_parquet(out / "scaling_results.parquet", index=False)
        pd.DataFrame(results).to_csv(out / "scaling_results.csv", index=False)
        print(f"{len(results)}/{len(jobs)} {engine} days={day} repeat={rep}: {item['status']}, {elapsed:.2f}s, peak {peak/1024**3:.2f} GiB", flush=True)
    meta = {"generated_at": datetime.now(timezone.utc).isoformat(), "runs": len(results),
            "repeats": args.repeats, "days": args.days, "seed": 20261214, "rss_limit_gib": args.rss_limit_gib,
            "timeout_seconds": args.timeout, "machine": platform.machine(), "physical_ram_gib": psutil.virtual_memory().total / 1024**3,
            "python": platform.python_version(), "os": platform.platform(),
            "java": subprocess.run(["java", "-version"], capture_output=True, text=True, check=True).stderr.strip(),
            "cpu_limit": "DuckDB 2 threads; Spark local[2]; Arrow/BLAS limited to 2",
            "cache": "Fresh engine process/session per run; OS cache uncontrolled, input export/validation warmed cache; randomized run order",
            "storage": "Identical local Parquet exports verified against shared HDFS; export time excluded for all engines",
            "query": "Hourly clean human LogOn counts + hourly raw flow counts/byte sums; same two SQL aggregates; correctness hash checked against V1",
            "scope": "Single laptop; Spark local mode; this measures data-size scaling, not a multi-host cluster speedup",
            "memory": "100ms sampled sum of worker and descendant RSS, includes Spark JVM; shared pages may be counted more than once",
            "versions": {n: importlib.metadata.version(n) for n in ["pandas", "duckdb", "pyspark", "pyarrow", "psutil"]},
            "inputs_sha256": hashlib.sha256((args.inputs / "inputs.json").read_bytes()).hexdigest(),
            "status_counts": pd.Series([r["status"] for r in results]).value_counts().to_dict()}
    (out / "scaling_metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    if any(r["status"] in {"error", "result_mismatch"} for r in results):
        raise SystemExit("Inspect worker errors/mismatches; these are not valid benchmark observations")


if __name__ == "__main__":
    main()
