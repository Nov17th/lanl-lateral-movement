# TV2 V9: two-physical-host Spark benchmark

This experiment compares Spark Standalone on a Mac and a Windows PC against
the tuned single-host DuckDB baseline in
[`reports/tv2/v9-capacity-recheck.md`](../reports/tv2/v9-capacity-recheck.md).
The workload is the same V9 hourly auth/flow aggregate and every completed
output must match the V1 result hash. The 16×/32× inputs are time-shifted copies
of the same 58-day observations, not additional independent LANL days.

## Resource and storage contract

- Spark 4.3.0 and Java 21; master and Python driver on the Mac. Spark Standalone
  Python applications use client mode.
- Two physical workers, one per host. Each advertises 4 CPU cores and 4 GiB
  worker memory. The benchmark requests 8 total executor cores, 4 per executor,
  and 3 GiB executor memory.
- The same `file:///tmp/v9-data` URI resolves to byte-identical projected
  Parquet on both hosts. On the Mac, `/tmp/v9-data` is a symlink to the local
  input root. On Windows, `D:\tmp\v9-data` is a junction to a verified mirror;
  the Windows Spark process starts from drive D. Verify the 2,784 files against
  the SHA-256 transfer manifest before 16×/32× runs. The 32× input totals
  19,673,792,909 compressed Parquet bytes.
- The Mac master uses `spark://192.168.0.102:7077` in this LAN session. Refresh
  both IPs before a later run. The driver uses port 7090, driver block manager
  7091, and executor block manager 7092. Each worker uses RPC port 7078 on its
  own host. Keep these services on the trusted LAN only.

The local mirrors let both workers read their own disk through the identical
URI. They are a benchmark input placement strategy, not the project's HDFS
deployment. Stage and checksum the files **before** timing. Record the staging
time and extra disk use separately; excluding them from job wall time is an
explicit limit of the comparison.

## Run and validate

Start the Mac Spark master and worker, then the Windows worker. Confirm the
master reports two `ALIVE` workers with 4 cores and 4 GiB each. A small Spark SQL
smoke run must show successful tasks on both worker IPs and no failed tasks.

From the repository root on the Mac, with the verified 32× mirror active on
both hosts, run:

```bash
.venv/bin/python analysis/run_v9_spark_cluster.py \
  --inputs ../lanl-data/v9-scale-inputs-32 \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-spark-cluster-20261217 \
  --event-dir /private/tmp/v9-spark-events-benchmark \
  --uri-root file:///tmp/v9-data \
  --master spark://192.168.0.102:7077 \
  --driver-host 192.168.0.102 \
  --required-hosts 192.168.0.102 192.168.0.107 \
  --copies 1 16 32 --repeats 3 --timeout 600
```

Each run starts a fresh driver process. The runner saves whole-process time,
query time, sampled Mac driver-process RSS, hash, and successful/failed task
counts by worker. A correct hash alone is insufficient: a valid run must have
successful tasks on **both** physical workers and zero failed tasks. Worker JVM
RSS is not included in the Mac driver RSS metric. OS cache is not cleared.

Compare medians and ranges with Mac DuckDB at 2/4/8 threads and Windows DuckDB
at 2 threads. The 60-second line in V9 is an illustrative experiment target,
not a team-approved service requirement. A cluster is warranted at a measured
load only if tuned single-host DuckDB misses an agreed deadline or resource
budget while the physical cluster meets it repeatably, including the extra
storage and operational cost.

The 17 Dec 2026 run completed 9/9 valid applications at 1×, 16×, and 32×.
Results, limits, and the engine decision are in
[`reports/tv2/v9-capacity-recheck.md`](../reports/tv2/v9-capacity-recheck.md).
The [result package](https://drive.google.com/file/d/1-AI24C59-_eTDVAjPtdOZpOBTboJLBTl/view?usp=drivesdk)
contains per-run logs, Spark event logs, and the transfer manifest; it does not
contain source Parquet.
