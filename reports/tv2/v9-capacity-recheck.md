# TV2 Q8 / V9: one-machine capacity recheck (16–17 Dec 2026)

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
The team has not agreed on an operational deadline, and no
physical Spark cluster was tested. These measurements do not
establish a universal "need Spark at N days" rule or a cluster crossover.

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

## When to test a physical cluster

First agree on a refresh deadline and host resource budget. A 60-second full
refresh is proposed for comparing the two available machines, not claimed as a
requirement of the original plan. If a real workload
or a clearly labelled load test misses that deadline, exhausts memory or disk,
or requires availability beyond one host, compare DuckDB on one host with Spark
on two **physical** worker hosts. Keep the query, input snapshot and result
validation identical; report end-to-end time, memory, disk and network costs.
The Windows result confirms that a second single host can complete this query
at 32×, while the tuned Mac meets the proposed 60-second target at that level.
The existing three HDFS DataNodes are containers on one laptop, so they do not
measure physical scale-out. Two machines may still show no speedup: that is a
valid result, not a reason to invent a crossover point.

## Reproduction and artifacts

Code: `analysis/run_v9_capacity.py`, `analysis/make_v9_scale_inputs.py`,
`analysis/run_v9_scale.py`. Run commands and data layout are documented in
`docs/tv2-analysis.md`. The compact view products are
`<LANL_CURATED>/tv2/capacity_results.parquet`, `capacity_metadata.json`,
`scale_results.parquet`, `scale_metadata.json`, `tuned_scale_results.parquet`,
`tuned_scale_metadata.json`, `windows_scale_summary.parquet`, and
`windows_scale_metadata.json`; the Windows files encode its reported summary
rather than individual runs. Mac CSV files and per-run logs
remain in their dated measurement directories outside Git. The input snapshot
manifest SHA-256 is recorded in the metadata. V9 displays the two new
experiments separately from the original three-engine comparison and compares
the Mac 2/4/8-thread and Windows 2-thread load-test summaries.
