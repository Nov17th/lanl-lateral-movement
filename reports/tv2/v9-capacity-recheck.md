# TV2 Q8 / V9: single-host and physical-cluster capacity (16–17 Dec 2026)

## Decision

Keep DuckDB on one machine for the measured hourly auth/flow aggregate. The real
58-day snapshot completed in about 3 seconds in the original three-engine test,
and 8 simultaneous DuckDB refreshes completed in a median 9.3 seconds. A
materialized load test repeating the snapshot 32 times (14.78 billion logical
input rows) completed in a median 88.6 seconds with DuckDB. Every completed
result matched the expected complete output hash. At 32× the original Mac
2-thread setting took a median 88.6 seconds, but 4 threads took 48.3 seconds
and 8 threads took 33.4 seconds on the same input. Thus the Mac meets the
**illustrative** 60-second target at 32× after tuning. The Windows 2-thread
setting met that target at 8× (37.0 seconds) but missed it at 16× (75.5 seconds).
The physical Spark cluster with one Mac and one Windows worker also completed
all nine measured runs correctly. Its median was 83.8 seconds at 16× and 122.1
seconds at 32×, versus 17.1 and 33.4 seconds for tuned Mac DuckDB. There is no
measured crossover through 32× for this query. The team has not agreed on an
operational deadline; these measurements do not establish a universal "need
Spark at N days" rule.

The original real-data experiment compared pandas, DuckDB and Spark local[2] on
1/7/15/30/58-day prefixes. Eager pandas was stopped by the experiment's 3 GiB
sampled RSS rule in 11/15 runs; this is not a proof that all pandas approaches
fail. At 58 days, DuckDB's median total time was 2.924 seconds and Spark
local[2]'s was 16.038 seconds. Neither test measured a multi-host cluster.

## A. Concurrent refreshes on real data

Each job was a fresh DuckDB process running the unchanged V9 hourly query on
the same 58-day, 461,838,314-row, 5,165,269,621-byte compressed input snapshot.
For each setting, three batches started 1, 2, 4 or 8 jobs nearly together. All
45 jobs completed and matched the independently produced V1 hourly result.
The table reports completion time of the whole batch, not the sum of jobs.

| Simultaneous jobs | Correct batches | Median batch seconds [min–max] | Max sampled batch RSS GiB |
| ---: | ---: | ---: | ---: |
| 1 | 3/3 | 2.96 [2.57–2.99] | 0.20 |
| 2 | 3/3 | 3.45 [3.14–3.64] | 0.36 |
| 4 | 3/3 | 4.74 [4.10–4.96] | 0.64 |
| 8 | 3/3 | 9.29 [8.44–10.15] | 1.15 |

The monitor stopped a batch above 8 GiB sampled process-tree RSS or 180
seconds; neither stop rule fired. Worker RSS is sampled every 50 ms and shared
pages may be double counted. The OS cache and other laptop activity were not
controlled. This is concurrent read demand on one host, not a multi-user
production workload or a physical cluster test.

## B. Growing input load test

The load-test files contain only the four columns used by the unchanged V9
query: auth `time, auth_orient` and flows `time, bytes`. Each copy repeats the
same 58-day observations and shifts `time` forward 58 days. Thus 2×–32× are
**synthetic load levels**, not additional independent LANL days or forecasts of
future traffic. A projected 1× baseline is included because its compressed
files are smaller than the original full-schema export. Every run used a fresh
process, DuckDB 2 threads with 1 GB internal memory and a 1 GB temporary-file
limit; the monitor used a 4 GiB RSS stop rule and a 300-second timeout.

| Copies of snapshot | Logical input rows | Projected Parquet bytes | Correct runs | Median total seconds [min–max] | Max sampled RSS GiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1× | 461,838,314 | 614,820,033 | 3/3 | 2.71 [2.60–3.26] | 0.17 |
| 2× | 923,676,628 | 1,229,664,822 | 3/3 | 5.32 [5.09–5.86] | 0.27 |
| 4× | 1,847,353,256 | 2,459,521,907 | 3/3 | 12.72 [10.41–13.88] | 0.30 |
| 8× | 3,694,706,512 | 4,918,763,303 | 3/3 | 21.55 [21.26–25.44] | 0.33 |
| 16× | 7,389,413,024 | 9,836,871,075 | 3/3 | 41.94 [41.53–42.53] | 0.73 |
| 32× | 14,778,826,048 | 19,673,792,909 | 3/3 | 88.64 [82.62–90.60] | 0.57 |

The projected 1× files and the original full-schema files are different input
encodings, so their compressed byte counts and run times should not be used to
infer a full-schema storage multiplier. The logical event count at 32× is 32
times the original. Repeating the
same files preserves their original patterns (including limited flow coverage)
and does not test new kinds of joins, skew or higher-cardinality groups. The OS
cache was not cleared; job order was randomized. This experiment measures the
single-host capacity of this particular hourly aggregation, not all project
queries. The 1×–8× runs were recorded on 16 Dec; the 16× and 32× runs were
recorded on 17 Dec with the same query and engine settings. Their OS cache and
background conditions were not identical.

## C. Second single-host benchmark: Windows

The Windows run followed `docs/tv2-windows-v9-benchmark.md` at repository commit
`b3094d93582a527fac93848880423d2e81252673`. All eight source archives
matched their SHA-256 checksums before extraction. The input contained 58 clean
auth days and 87 Parquet files; source data was not changed. The host ran
Windows 11 build 26300 with 15.11 GiB RAM and 16 logical CPUs. It used Python
3.14.7, DuckDB 2.0.0, pandas 3.1.1, PyArrow 26.0.1, and psutil 7.2.2. DuckDB
used two threads. The run had a 4 GiB sampled RSS stop rule and a 300-second
timeout. All 12/12 runs completed with `status=ok` and matched the V1 output hash.

| Copies | Logical input rows | Windows projected Parquet bytes | Windows median seconds [min–max] | Max sampled RSS GiB | Mac median seconds |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1× | 461,838,314 | 614,813,775 | 4.84 [4.84–5.04] | 0.16 | 2.71 |
| 8× | 3,694,706,512 | 4,918,713,137 | 37.03 [36.93–37.43] | 0.80 | 21.55 |
| 16× | 7,389,413,024 | 9,836,770,910 | 75.45 [75.34–75.94] | 1.53 | 41.94 |
| 32× | 14,778,826,048 | 19,673,593,111 | 168.35 [167.37–169.71] | 2.98 | 88.64 |

The Windows medians were 1.72–1.90 times the Mac **2-thread** medians for these
measured settings. Both hosts completed 32× within the experiment's memory and
time limits; missing the illustrative 60-second target does not mean DuckDB failed.
The Windows projected Parquet bytes differ slightly from the Mac's; OS cache
was not controlled. The 8×–32× inputs remain repeated, time-shifted copies of
the same 58 days. These results were reported by the Windows benchmark session
on 17 Dec 2026. Its per-run CSV, metadata, and logs remain on the Windows host;
the Mac dashboard currently uses the reported four-row summary.
The [Windows summary package](https://drive.google.com/file/d/11yd2IBakVFLjVjT9D-dUYp7IPQSHxSsd/view?usp=drivesdk)
contains its four-row Parquet table and measurement metadata; it is not a
replacement for the Windows per-run CSV and logs.

## D. Mac single-host tuning before a cluster decision

The original DuckDB runs held the engine to two threads, 1 GiB internal memory,
and 1 GiB temporary-file budget. The same Mac, materialized inputs, query,
result-hash check, and fresh-process runner were used again with four and eight
threads. Internal memory and temporary-file limits were each 4 GiB, with a
10 GiB sampled process-tree RSS stop rule and the same 300-second timeout.
All 12/12 runs completed correctly. The results below are whole-process times;
OS cache was not controlled.

| Mac DuckDB threads | Copies | Correct runs | Median seconds [min–max] | Max sampled RSS GiB |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 16× | 3/3 | 25.07 [24.91–25.39] | 0.46 |
| 4 | 32× | 3/3 | 48.30 [44.97–50.18] | 0.57 |
| 8 | 16× | 3/3 | 17.10 [16.82–17.19] | 0.70 |
| 8 | 32× | 3/3 | 33.45 [32.09–34.74] | 1.24 |

The speedup may reflect both more threads and different cache/background
conditions; it is not a controlled thread-scaling law. The operational conclusion
is narrower and direct: this one Mac completed the 32× V9 query repeatedly in
under 60 seconds with either tested tuned configuration. The earlier 2-thread
miss must not be presented as evidence that a cluster is needed at 32×.
The [Mac tuning package](https://drive.google.com/file/d/1bCkkwJawY6geR9y1ZpdGkJUb4HyhiK6W/view?usp=drivesdk)
contains all 12 run rows, metadata, and per-run logs.

## E. Spark on two physical hosts

A Spark 4.3.0 Standalone master and Python driver ran on the Mac, with one
four-core, 4 GiB worker on the Mac and one on the Windows PC. Each application
requested at most eight executor cores and 3 GiB per executor. Both hosts read
byte-identical projected Parquet through a local `file:///tmp/v9-data` path.
The 32× input had 2,784 files and 19,673,792,909 compressed bytes on each host;
all files in the Windows mirror passed SHA-256 verification before testing.
The V9 hourly aggregation, expected output hash, and load levels were the same
as the single-host Mac test. Each of the nine measured runs used a fresh driver.

| Copies | Spark correct runs | Spark median seconds [min–max] | Mac DuckDB 2 threads | Mac DuckDB 8 threads | Max sampled Mac driver-tree RSS GiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1× | 3/3 | 22.66 [14.90–23.07] | 2.71 | Not measured | 0.58 |
| 16× | 3/3 | 83.78 [67.19–87.18] | 41.94 | 17.10 | 0.59 |
| 32× | 3/3 | 122.10 [122.06–150.73] | 88.64 | 33.45 | 0.66 |

All nine Spark result hashes matched the V1 hourly result at their respective
load levels. Spark event logs showed successful tasks on **both physical
workers** and zero failed tasks in every run. Windows handled fewer tasks than
the Mac (8–10 of 79 at 1×; 105–202 of 1,515 at 16×; 338–478 of 3,026 at 32×),
so the cluster was valid but the work was unevenly distributed. The sampled RSS
column covers the Mac driver process tree only; it cannot be compared with the
single-host DuckDB RSS as total cluster memory. OS cache was not cleared and
the nine run orders were randomized.

The mirrored 32× input occupied about 18.32 GiB **on each host**. Preparing the
Windows mirror took about 1,925 seconds over the LAN, including reuse and
download of verified files; that staging time and the duplicate storage are
excluded from the Spark job times. The benchmark therefore compares refresh
time *after* staging, not first-use end-to-end delivery or the project's HDFS
deployment. The [reproduction runbook](../../docs/tv2-spark-cluster-benchmark.md)
records the resource settings, paths, and validity checks.
The [Spark cluster result package](https://drive.google.com/file/d/1-AI24C59-_eTDVAjPtdOZpOBTboJLBTl/view?usp=drivesdk)
contains all nine run rows, metadata, per-run logs, Spark event logs, and the
SHA-256 transfer manifest; it contains no source Parquet.

For this specific hourly aggregate, even the physical cluster did not beat
tuned DuckDB on one Mac at any measured level. It also missed the illustrative
60-second line at 16× and 32×, whereas Mac DuckDB with eight threads met it.
This is evidence against choosing Spark for the current V9 workload through
32×. It does not prove that Spark can never help with a larger, different, or
distributed workload.

Against the **Windows two-thread** DuckDB baseline, the comparison differs:
the cluster's 32× median of 122.10 seconds beat Windows DuckDB's 168.35
seconds; all three cluster runs at that level finished before the fastest of
the three Windows runs. At 16×, their medians were 83.78 and 75.45 seconds,
respectively. The plotted lines therefore cross somewhere between two
measured levels, but no exact crossing load was measured. This is not a
like-for-like resource comparison: Spark used two hosts and eight executor
cores, while Windows DuckDB used one host and two threads. The Windows
standalone Parquet bytes also differed slightly from the Mac-mirrored input.

## Engine decision and next trigger

### Completed three-configuration comparison, 18 Dec

The remaining two-worker Spark loads at 2×, 4× and 8× completed nine valid
runs, with medians of 36.13, 39.76 and 51.87 seconds respectively. They
matched the V1 output hash and completed tasks on both physical workers with
zero task failures. Together with the earlier results, the comparison now
has 54 correct runs and all six load levels for each configuration.

At 32×, the four-thread DuckDB baseline took 53.53 seconds, Spark with one
Mac worker took 323.16 seconds, and Spark with Mac and Windows workers took
122.10 seconds. The second worker reduced Spark's median by 62.2% (2.65×
speedup). DuckDB on one Mac completed every measured load sooner than either
Spark configuration. Every configuration completed within the experiment's
600-second timeout. Measurements span two sessions with uncontrolled cache
and host load. Full ranges and the comparison table are in
[`docs/tv2-v9-three-config.md`](../../docs/tv2-v9-three-config.md).

First agree on a refresh deadline and host resource budget. A 60-second full
refresh was proposed for comparing the two available machines; it is not a
requirement of the original plan. If the actual workload later misses that
deadline, exhausts one host's memory or disk, or needs availability beyond one
host, repeat the comparison with the new workload and include staging,
duplicate storage, network, and operations. The present two-host result
provides no crossover point through 32× and should not be extrapolated into
one. The existing three HDFS DataNodes are containers on one laptop; this Spark
experiment is the separate physical scale-out test.

## Reproduction and artifacts

Code: `analysis/run_v9_capacity.py`, `analysis/make_v9_scale_inputs.py`,
`analysis/run_v9_scale.py`, and `analysis/run_v9_spark_cluster.py`. Run commands
and data layout are documented in `docs/tv2-analysis.md` and
`docs/tv2-spark-cluster-benchmark.md`. The compact view products are
`<LANL_CURATED>/tv2/capacity_results.parquet`, `capacity_metadata.json`,
`scale_results.parquet`, `scale_metadata.json`, `tuned_scale_results.parquet`,
`tuned_scale_metadata.json`, `windows_scale_summary.parquet`,
`windows_scale_metadata.json`, `spark_cluster_results.parquet`, and
`spark_cluster_metadata.json`; the Windows files encode its reported summary
rather than individual runs. Mac CSV files, Spark event logs and per-run logs
remain in their dated measurement directories outside Git. The input snapshot
manifest SHA-256 is recorded in the metadata. V9 displays the concurrency and
load tests separately from the original three-engine comparison, and compares
the Mac 2/4/8-thread and Windows 2-thread DuckDB results with the two-host
Spark cluster at the measured load levels.
