# TV2 Q8 / V9: one-machine capacity recheck (16 Dec 2026)

## Decision

Keep DuckDB on one machine for the measured hourly auth/flow aggregate. The real
58-day snapshot completed in about 3 seconds in the original three-engine test,
and 8 simultaneous DuckDB refreshes completed in a median 9.3 seconds. A
materialized load test repeating the snapshot eight times (3.69 billion logical
input rows) completed in a median 21.6 seconds with DuckDB. Every completed
result matched the expected complete output hash. No physical Spark cluster was
tested, and no cluster crossover was observed. The team has not specified a
refresh deadline, so these measurements alone cannot establish a universal
"need Spark at N days" rule.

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
same 58-day observations and shifts `time` forward 58 days. Thus 2×–8× are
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

The projected 1× files and the original full-schema files are different input
encodings, so their compressed byte counts and run times should not be used to
infer an 8× storage multiplier. The logical event count is 8×. Repeating the
same files preserves their original patterns (including limited flow coverage)
and does not test new kinds of joins, skew or higher-cardinality groups. The OS
cache was not cleared; job order was randomized. This experiment measures the
single-host capacity of this particular hourly aggregation, not all project
queries.

## When to test the second machine

First agree on a refresh deadline and host resource budget. If a real workload
or a clearly labelled load test misses that deadline, exhausts memory or disk,
or requires availability beyond one host, compare DuckDB on one host with Spark
on two **physical** worker hosts. Keep the query, input snapshot and result
validation identical; report end-to-end time, memory, disk and network costs.
The existing three HDFS DataNodes are containers on one laptop, so they do not
measure physical scale-out. Two machines may still show no speedup: that is a
valid result, not a reason to invent a crossover point.

## Reproduction and artifacts

Code: `analysis/run_v9_capacity.py`, `analysis/make_v9_scale_inputs.py`,
`analysis/run_v9_scale.py`. Run commands and data layout are documented in
`docs/tv2-analysis.md`. The compact view products are
`<LANL_CURATED>/tv2/capacity_results.parquet`, `capacity_metadata.json`,
`scale_results.parquet` and `scale_metadata.json`; CSV files and per-run logs
remain in their dated measurement directories outside Git. The input snapshot
manifest SHA-256 is recorded in the metadata. V9 displays the two new
experiments separately from the original three-engine comparison.
