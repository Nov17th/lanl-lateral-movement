#!/usr/bin/env python3
"""Benchmark V9 Spark SQL on two physical workers with mirrored Parquet inputs."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.run_v9_capacity import rss_tree, stop_tree
from analysis.run_v9_scale import expected_hash
from analysis.tv2_common import AUTH_SQL, FLOW_SQL, canonical, input_files, result_hash


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True,
                        help="Local copy of the materialized V9 input and manifest")
    parser.add_argument("--hourly", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--event-dir", type=Path, required=True)
    parser.add_argument("--uri-root", required=True,
                        help="Identical file:// URI path available on both workers")
    parser.add_argument("--master", required=True)
    parser.add_argument("--driver-host", required=True)
    parser.add_argument("--required-hosts", nargs="+", required=True)
    parser.add_argument("--copies", nargs="+", type=int, default=[1, 16, 32])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--driver-rss-limit-gib", type=float, default=8)
    parser.add_argument("--cores-max", type=int, default=8)
    parser.add_argument("--executor-cores", type=int, default=4)
    parser.add_argument("--executor-memory", default="3g")
    parser.add_argument("--shuffle-partitions", type=int, default=8)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--result", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if min(args.copies) < 1 or min(args.repeats, args.timeout, args.cores_max,
                                    args.executor_cores, args.shuffle_partitions) < 1:
        parser.error("Positive copies, repeats, timeout and cores are required")
    if not args.master.startswith("spark://") or not args.uri_root.startswith("file://"):
        parser.error("Use a Spark Standalone master and the mirrored file:// input URI")
    if not args.worker and (args.out.resolve() == ROOT or ROOT in args.out.resolve().parents):
        parser.error("Keep generated results outside Git")
    return args


def selection(inputs, uri_root, copies):
    _, _, files = input_files(inputs, 58 * copies)
    auth = [f"{uri_root.rstrip('/')}/{r['layer']}/{r['path']}"
            for r in files if r["layer"] == "clean"]
    flows = [f"{uri_root.rstrip('/')}/{r['layer']}/{r['path']}"
             for r in files if r["layer"] == "raw"]
    return auth, flows, files


def worker(args):
    from pyspark.sql import SparkSession

    auth, flows, files = selection(args.inputs, args.uri_root, args.copies[0])
    started = time.perf_counter()
    spark = (SparkSession.builder.appName(f"LANL-V9-cluster-{args.copies[0]}x")
             .master(args.master)
             .config("spark.driver.host", args.driver_host)
             .config("spark.driver.bindAddress", "0.0.0.0")
             .config("spark.driver.port", "7090")
             .config("spark.driver.blockManager.port", "7091")
             .config("spark.blockManager.port", "7092")
             .config("spark.cores.max", str(args.cores_max))
             .config("spark.executor.cores", str(args.executor_cores))
             .config("spark.executor.memory", args.executor_memory)
             .config("spark.sql.shuffle.partitions", str(args.shuffle_partitions))
             .config("spark.ui.enabled", "false")
             .config("spark.eventLog.enabled", "true")
             .config("spark.eventLog.compress", "false")
             .config("spark.eventLog.dir", args.event_dir.resolve().as_uri())
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    initialized = time.perf_counter() - started
    app_id = spark.sparkContext.applicationId
    try:
        tick = time.perf_counter()
        spark.read.parquet(*auth).createOrReplaceTempView("auth")
        spark.read.parquet(*flows).createOrReplaceTempView("flows")
        rows = canonical([tuple(r) for r in spark.sql(AUTH_SQL).collect()],
                         [tuple(r) for r in spark.sql(FLOW_SQL).collect()])
        result = {"application_id": app_id, "engine_init_seconds": initialized,
                  "query_seconds": time.perf_counter() - tick,
                  "result_hash": result_hash(rows), "output_hours": len(rows),
                  "input_files": len(files)}
        args.result.write_text(json.dumps(result, indent=2) + "\n")
    finally:
        spark.stop()


def task_counts(event_dir, app_id):
    paths = list((event_dir / f"eventlog_v2_{app_id}").glob("events_*"))
    if not paths:
        return {}, {}, False
    success, failed = Counter(), Counter()
    for path in paths:
        if path.suffix:
            raise ValueError(f"Expected uncompressed Spark event log: {path}")
        for line in path.open():
            event = json.loads(line)
            if event.get("Event") == "SparkListenerTaskEnd":
                host = event["Task Info"]["Host"]
                reason = event["Task End Reason"].get("Reason")
                (success if reason == "Success" else failed)[host] += 1
    return dict(success), dict(failed), True


def measured_run(args, copies, repeat, expected, inventory):
    name = f"spark-cluster-x{copies}-r{repeat}"
    result_path = args.out / f"{name}.json"
    result_path.unlink(missing_ok=True)
    command = [sys.executable, str(Path(__file__).resolve()),
               "--worker", "--inputs", str(args.inputs), "--hourly", str(args.hourly),
               "--out", str(args.out), "--event-dir", str(args.event_dir),
               "--uri-root", args.uri_root, "--master", args.master,
               "--driver-host", args.driver_host, "--required-hosts", *args.required_hosts,
               "--copies", str(copies), "--cores-max", str(args.cores_max),
               "--executor-cores", str(args.executor_cores),
               "--executor-memory", args.executor_memory,
               "--shuffle-partitions", str(args.shuffle_partitions),
               "--result", str(result_path)]
    env = {**os.environ, "SPARK_LOCAL_IP": args.driver_host,
           "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"}
    started = time.perf_counter()
    peak, status = 0, "ok"
    with (args.out / f"{name}.log").open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=log, env=env,
                                   start_new_session=(os.name == "posix"))
        try:
            while process.poll() is None:
                peak = max(peak, rss_tree(process))
                if peak > args.driver_rss_limit_gib * 1024**3:
                    status = "driver_memory_limit"
                    stop_tree(process)
                    break
                if time.perf_counter() - started > args.timeout:
                    status = "timeout"
                    stop_tree(process)
                    break
                time.sleep(0.1)
        except BaseException:
            stop_tree(process)
            raise
    process.wait()
    row = {"copies": copies, "repeat": repeat, "status": status,
           "wall_seconds": time.perf_counter() - started,
           "peak_driver_tree_rss_gib": peak / 1024**3, **inventory}
    if status == "ok":
        if process.returncode != 0 or not result_path.is_file():
            row["status"] = "error"
        else:
            result = json.loads(result_path.read_text())
            row.update(result)
            success, failed, found = task_counts(args.event_dir, result["application_id"])
            row["successful_tasks_by_host"] = json.dumps(success, sort_keys=True)
            row["failed_tasks_by_host"] = json.dumps(failed, sort_keys=True)
            if result["result_hash"] != expected:
                row["status"] = "result_mismatch"
            elif not found or failed or any(success.get(host, 0) == 0 for host in args.required_hosts):
                row["status"] = "distribution_invalid"
    return row


def main():
    args = arguments()
    if args.worker:
        worker(args)
        return
    args.inputs = args.inputs.resolve()
    manifest = json.loads((args.inputs / "inputs.json").read_text())
    if not manifest.get("synthetic") or manifest.get("cycle_days") != 58:
        raise SystemExit("Expected the explicitly labelled synthetic V9 input")
    if max(args.copies) > manifest["copies"]:
        raise SystemExit("Requested more copies than materialized input")
    args.out.mkdir(parents=True, exist_ok=True)
    args.event_dir.mkdir(parents=True, exist_ok=True)
    hourly = pd.read_parquet(args.hourly)
    expected = {copies: expected_hash(hourly, copies) for copies in args.copies}
    inventory = {}
    for copies in args.copies:
        _, _, files = selection(args.inputs, args.uri_root, copies)
        inventory[copies] = {"input_rows": sum(r["rows"] for r in files),
                             "input_bytes": sum((args.inputs / r["layer"] / r["path"]).stat().st_size
                                                for r in files),
                             "input_files": len(files)}
    jobs = [(copies, repeat) for repeat in range(1, args.repeats + 1)
            for copies in args.copies]
    random.Random(20261217).shuffle(jobs)
    rows = []
    for index, (copies, repeat) in enumerate(jobs, 1):
        row = measured_run(args, copies, repeat, expected[copies], inventory[copies])
        rows.append(row)
        pd.DataFrame(rows).to_csv(args.out / "cluster_results.csv", index=False)
        pd.DataFrame(rows).to_parquet(args.out / "cluster_results.parquet", index=False)
        print(f"{index}/{len(jobs)} {copies}x repeat {repeat}: {row['status']}; "
              f"{row['wall_seconds']:.2f}s", flush=True)
    metadata = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "scope": "Physical Spark Standalone cluster: one Mac worker and one Windows worker",
                "master": args.master, "required_hosts": args.required_hosts,
                "uri_root": args.uri_root, "storage": "Identical projected Parquet mirrored locally on both hosts; staging excluded from wall time",
                "input_manifest_sha256": hashlib.sha256((args.inputs / "inputs.json").read_bytes()).hexdigest(),
                "copies": args.copies, "repeats": args.repeats,
                "cores_max": args.cores_max, "executor_cores": args.executor_cores,
                "executor_memory": args.executor_memory,
                "shuffle_partitions": args.shuffle_partitions,
                "timeout_seconds": args.timeout,
                "driver_rss_limit_gib": args.driver_rss_limit_gib,
                "memory_caveat": "RSS covers Mac driver process tree, not worker JVMs on either host",
                "cache": "OS cache not cleared; order randomized; fresh driver process per run",
                "machine": platform.platform(),
                "status_counts": pd.Series([r["status"] for r in rows]).value_counts().to_dict()}
    (args.out / "cluster_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    if any(row["status"] in {"error", "result_mismatch"} for row in rows):
        raise SystemExit("Cluster run failed; inspect per-run logs")


if __name__ == "__main__":
    main()
