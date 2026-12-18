# TV2 V9: one-host versus two-host scaling experiment

## Question and design

At 1×, 2×, 4×, 8×, 16× and 32× copies of the same 58-day LANL snapshot, measure
the same V1 hourly auth/flow aggregate under three configurations:

1. DuckDB on one Mac: four threads, 3 GiB DuckDB memory limit, 3 GiB temp limit.
2. Spark Standalone with one Mac worker: four executor cores and 3g executor heap.
3. Spark Standalone with Mac and Windows workers: four executor cores and 3g
   executor heap **per worker** (eight cores and 6g executor heap total).

This is a **scale-out** comparison. Adding a worker increases total compute and
memory resources; it is not an equal-total-resource speed contest. The Spark
driver, master and worker processes add memory beyond the executor heap. Both
Spark arms use Standalone mode so the worker-count change is interpretable.
The Mac and Windows CPUs/OSes differ, so this does not isolate machine count
from host identity. Record that limit with the result.

Every measured point uses three fresh driver processes and must match the
expected V1 result hash. The two-host runs must show successful tasks on **both**
worker IPs and no failed tasks. Preserve failed or timed-out attempts as
outcomes, not as zero-second points. Plot the median wall time with min–max
whiskers for completed runs. The x-axis uses equally spaced doubling levels;
line segments merely join measured points and do not forecast a crossover.

## Input and timing scope

The 2×–32× inputs repeat and time-shift the same 58 real observation days. They
are synthetic volume tests, not additional independent LANL days. The
projected Parquet files are byte-identical on both hosts through
`file:///tmp/v9-data`; Windows uses a verified junction under `D:\tmp`.
Input staging, mirror storage, and Spark worker/master startup are outside the
fresh driver wall time. OS cache is not controlled. The per-run outputs and
logs are stored outside Git; only the runner, derived summaries and figure
belong in the repository/data handoff.

The initial runs used Mac `192.168.0.102` and Windows `192.168.0.107`. Use the
current addresses when starting the master, workers and driver. Keep the
Windows worker stopped for the one-worker arm, then start it and verify two
`ALIVE` workers before the two-worker arm.

## Commands

Run from the repository root after installing the versions recorded in
[`tv2-spark-cluster-benchmark.md`](tv2-spark-cluster-benchmark.md):

```bash
.venv/bin/python analysis/run_v9_scale.py \
  --inputs ../lanl-data/v9-scale-inputs-32 \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-three-config-duckdb-20261217 \
  --copies 1 2 4 8 16 32 --engines duckdb --repeats 3 \
  --duckdb-threads 4 --duckdb-memory-gib 3 --duckdb-temp-gib 3 \
  --rss-limit-gib 5 --timeout 600
```

For the Spark runner, use `--required-hosts 192.168.0.102 --cores-max 4`
with one worker, then `--required-hosts 192.168.0.102 192.168.0.107
--cores-max 8` with both workers. In both cases use `--executor-cores 4
--executor-memory 3g --shuffle-partitions 8 --copies 1 2 4 8 16 32
--repeats 3 --timeout 600` and the same input/URI paths as the
[cluster runbook](tv2-spark-cluster-benchmark.md). The first nine two-worker
runs at 1×, 16× and 32× were already measured with these settings. Run only
the missing 2×, 4× and 8× levels, then combine all rows with
`analysis/build_v9_three_config.py`.

The complete experiment recorded 54 correct runs, three at each load for each
configuration. The missing two-worker levels were measured on 18 Dec 2026
using Mac `192.168.0.107` and Windows `192.168.0.108`. All nine new runs
matched the expected V1 output hash and executed successful tasks on both
workers with zero failed tasks. Windows used Java 21.0.13.1 and Spark 4.3.0.

| Input copies | DuckDB, 1 Mac | Spark, 1 Mac | Spark, Mac + Windows |
| --- | ---: | ---: | ---: |
| 1× | 1.67 s | 37.19 s | 22.66 s |
| 2× | 3.47 s | 40.06 s | 36.13 s |
| 4× | 6.58 s | 74.69 s | 39.76 s |
| 8× | 12.80 s | 71.87 s | 51.87 s |
| 16× | 27.18 s | 193.62 s | 83.78 s |
| 32× | 53.53 s | 323.16 s | 122.10 s |

Values are fresh-process wall-time medians. The line plot shows all six
measured doubling levels and min–max whiskers. Adding the second Spark worker
reduced the median time at 32× by 62.2%, giving a 2.65× speedup. DuckDB on
one Mac completed every tested level sooner than either Spark configuration.
The observed one-worker Spark range at 32× was 204.15–356.75 s, showing
substantial variation across three repeats. OS cache and host load were
uncontrolled, and the measurements span sessions on 17 and 18 Dec.

The dashboard reads `three_config_results.parquet` (54 rows) and
`spark_cluster_results.parquet` (18 rows) from `curated/tv2/`. Their matching
metadata records the worker budgets and measurement sessions. The
`v9-three-config-trend.html` figure is a standalone interactive plot.
The [complete result package](https://drive.google.com/file/d/1UDz1TYmd9ApnxMgLvClB8Dzp_H-fBqah/view?usp=drivesdk)
contains the plot, combined tables, source run records, per-run logs and the
new two-worker event logs. The [shared TV2 data folder](https://drive.google.com/drive/folders/1XeEV7K1GEAWDooSE0RoUiPcZoJsWwsub)
contains the updated dashboard Parquet and metadata files.

## Reading the result

The one-host limit must be defined before declaring a winner: an agreed
refresh deadline, RAM/disk budget, or explicit failure criterion. If the
one-host DuckDB and one-worker Spark arms both miss it at a load while the
two-worker arm repeatedly meets it, the experiment shows a practical reason
to scale out for this workload. A drawn line crossing or a proposed deadline
is not a measured capacity limit.
