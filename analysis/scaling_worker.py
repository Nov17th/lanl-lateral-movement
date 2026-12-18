"""One fresh-process run of the identical Q1 hourly workload."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.tv2_common import input_files, canonical, result_hash, AUTH_SQL, FLOW_SQL


def compute(engine, auth, flows, duckdb_threads=2, duckdb_memory_gib=1,
            duckdb_temp_gib=1):
    started = time.perf_counter()
    session = None
    if engine == "pandas":
        import pandas as pd
        import pyarrow as pa
        pa.set_cpu_count(2)
        init = time.perf_counter() - started
        tick = time.perf_counter()
        a = pd.read_parquet(auth, columns=["time", "auth_orient"], partitioning=None)
        dtypes = {k: str(v) for k, v in a.dtypes.items()}
        a = a.loc[a.auth_orient == "LogOn", ["time"]]
        a["hour_bin"] = (a.time - 1) // 3600
        ar = list(a.groupby("hour_bin").size().items())
        del a
        f = pd.read_parquet(flows, columns=["time", "bytes"], partitioning=None)
        f["hour_bin"] = (f.time - 1) // 3600
        g = f.groupby("hour_bin").agg(flow_count=("time", "size"), flow_bytes=("bytes", "sum"))
        fr = list(g.itertuples(name=None))
        rows = canonical(ar, fr)
        elapsed = time.perf_counter() - tick
        details = {"pandas_dtypes": dtypes, "mode": "eager projected read_parquet; no batching"}
    elif engine == "duckdb":
        import duckdb
        session = duckdb.connect()
        session.execute(f"SET threads={int(duckdb_threads)}")
        session.execute(f"SET memory_limit='{int(duckdb_memory_gib)}GB'")
        session.execute(f"SET max_temp_directory_size='{int(duckdb_temp_gib)}GB'")
        session.execute("SET preserve_insertion_order=false")
        init = time.perf_counter() - started
        tick = time.perf_counter()
        session.read_parquet(auth, hive_partitioning=False).create_view("auth")
        session.read_parquet(flows, hive_partitioning=False).create_view("flows")
        rows = canonical(session.execute(AUTH_SQL).fetchall(), session.execute(FLOW_SQL).fetchall())
        elapsed = time.perf_counter() - tick
        details = {"memory_limit": f"{duckdb_memory_gib}GB", "threads": duckdb_threads,
                   "max_temp_directory_size": f"{duckdb_temp_gib}GB"}
        session.close()
    else:
        from pyspark.sql import SparkSession
        session = (SparkSession.builder.master("local[2]").appName("LANL-TV2-scaling")
                   .config("spark.driver.memory", "1g").config("spark.executor.memory", "1g")
                   .config("spark.ui.enabled", "false").config("spark.driver.host", "127.0.0.1")
                   .config("spark.driver.bindAddress", "127.0.0.1")
                   .config("spark.sql.shuffle.partitions", "2").getOrCreate())
        session.sparkContext.setLogLevel("ERROR")
        init = time.perf_counter() - started
        tick = time.perf_counter()
        try:
            session.read.parquet(*auth).createOrReplaceTempView("auth")
            session.read.parquet(*flows).createOrReplaceTempView("flows")
            rows = canonical([tuple(r) for r in session.sql(AUTH_SQL).collect()],
                             [tuple(r) for r in session.sql(FLOW_SQL).collect()])
            elapsed = time.perf_counter() - tick
        finally:
            session.stop()
        details = {"master": "local[2]", "driver_heap": "1g", "executor_heap": "1g", "shuffle_partitions": 2}
    return {"engine_init_seconds": init, "query_seconds": elapsed, "result_hash": result_hash(rows),
            "output_hours": len(rows), "auth_logons": sum(r[1] for r in rows),
            "flow_rows": sum(r[2] for r in rows), "flow_bytes": sum(r[3] for r in rows), "details": details}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["pandas", "duckdb", "spark"], required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--days", type=int, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--duckdb-threads", type=int, default=2)
    parser.add_argument("--duckdb-memory-gib", type=int, default=1)
    parser.add_argument("--duckdb-temp-gib", type=int, default=1)
    args = parser.parse_args()
    if min(args.duckdb_threads, args.duckdb_memory_gib, args.duckdb_temp_gib) < 1:
        parser.error("DuckDB threads and memory limits must be positive")
    auth, flows, _ = input_files(args.inputs, args.days)
    result = compute(args.engine, auth, flows, args.duckdb_threads,
                     args.duckdb_memory_gib, args.duckdb_temp_gib)
    args.result.write_text(json.dumps(result, indent=2) + "\n")
