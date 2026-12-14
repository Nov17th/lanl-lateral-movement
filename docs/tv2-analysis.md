# TV2 B5/B6: V1 rhythm and V9 scaling

Both views follow TV5's `render()` contract and shared Plotly style from
`minhvh-dev` commit `ade9241`. The shared style/config are retained unchanged.
`dashboard/tv2_app.py` previews the two real-data TV2 views locally. TV5 can
register `dashboard.views.network_rhythm.render` as V1 and
`dashboard.views.scaling.render` as V9 in its full dashboard.

## Reproduce from the shared store

Start Docker and the HDFS cluster using [the runbook](hdfs.md). Run these commands
from the repository root; keep both exported inputs and derived tables outside
Git. The metadata directory contains TV2's pinned raw and clean receipts.

```bash
.venv/bin/python -m pip install -r requirements-tv2.txt
.venv/bin/python pipeline/export_tv2_inputs.py \
  --metadata-dir ../lanl-data --dest ../lanl-data/tv2-inputs
.venv/bin/python analysis/network_rhythm.py \
  --inputs ../lanl-data/tv2-inputs --out ../lanl-data/curated/tv2
.venv/bin/python analysis/run_scaling.py \
  --inputs ../lanl-data/tv2-inputs --out ../lanl-data/curated/tv2 \
  --repeats 3 --rss-limit-gib 3 --timeout 180
.venv/bin/python analysis/export_tv2_figures.py --data ../lanl-data/curated/tv2
.venv/bin/python -m streamlit run dashboard/tv2_app.py \
  --server.address 127.0.0.1 --server.port 8502 \
  --browser.gatherUsageStats false
```

The dashboard reads `<LANL_CURATED>/tv2/`; if LANL_CURATED is not exported in the
environment, it defaults to the sibling `lanl-data/curated/` directory. This
adds only a `tv2/` subdirectory, preserving TV3's six existing table paths.
Java 17 or newer is needed for the pinned Spark release; the recorded run uses
Java 21. Spark UI and driver communication bind locally.

The exporter reads 58 clean auth and 29 raw flow files from HDFS and checks every
byte count/SHA-256 against the original receipts. All engines then read the
same local exports. HDFS export time is excluded from every timed workload.
This avoids comparing local pandas I/O with remote Spark I/O. Input-file hashes
and provenance remain in the external `inputs.json` manifest.

## B5 / V1 contract and interpretation

`network_hourly.parquet` has one row per relative hour over 58 days (1,392 rows):

- `hour_bin` is the unique key; `day=hour_bin//24+1`, `hour=hour_bin%24`.
- `auth_logons` counts clean human-success `LogOn` events only.
- `flow_count` counts raw flows and `flow_bytes` sums their byte fields, assigned
  to the hour of the flow's start. Duration is not spread across hour boundaries.
- `flow_coverage` is full/partial/sparse/none using TV3's median-day-count rule.
  No-data days have NULL flow metrics; a zero on a thin day means no rows were
  observed, rather than proof that the network was idle.
- Each metric has `_median`, `_lower`, `_upper`, `_history` fields. For a given
  hour, only the previous seven days at the same relative hour and collection
  regime enter its reference band. At least three earlier observations are
  required. The band is median ± 3×1.4826×MAD, truncated at zero below.

The band is descriptive, not a fitted confidence interval or an attack score.
It does not require a supposedly benign training period; potential attacks can
be present in the history. Baselines are computed before display filters and
never use future values. When coverage changes at day 16, previous full days
are not mixed with partial days to explain the collection drop as unusual
network activity. Initial insufficient-history bands remain NULL.

V1 displays auth on days 1–58 and flows on days 1–23. Run-sequence plots show
actual counts plus the reference band. The hour-of-day profile uses the median
over selected days. Peaks refer to anonymized relative hours, not a reconstructed
calendar, timezone or verified office schedule.

`network_acf.parquet` contains metric/regime/lag/ACF/sample-size rows, keyed by
`metric, regime, lag_hours`. Auth uses all 58 days. Flows are split into full
days 1–15 and partial days 16–23, preventing the collection change from being
treated as one stationary series. Lags stop at min(168, number of hours/2);
the short partial segment cannot support the displayed 7-day lag. ACF is
computed on the full named segment, independent of the view's day filter.

Sources: [Statsmodels ACF](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.acf.html),
the project plan's Q1/V1 and the existing flow-coverage SQL.

## B6 / V9 experiment contract

The portable SQL in `analysis/sql/` defines two aggregates: hourly LogOn counts
from clean auth and hourly flow counts/byte sums. pandas implements the same
filters, one-based time conversion and sums. The outputs are outer-combined
into identical integer rows. Each successful run's complete result hash must
match the independently produced V1 aggregate for the same day prefix.

The matrix is pandas, DuckDB and Spark × 1/7/15/30/58 day prefixes × 3 repeats,
in a deterministic shuffled order. Input bytes, files and actual input rows are
recorded because flow volume largely stops growing after day 23. The experiment
uses real day prefixes, not replicated or invented data.

Each run starts a fresh process (and Spark session). Total wall time includes
imports, engine startup, reads, aggregation and shutdown; `query_seconds`
separately measures the workload after engine initialization. pandas uses eager
projected `read_parquet`, rather than a batched algorithm. DuckDB uses 2 threads
and a 1 GB internal limit; Spark uses local[2], 1 GB driver/executor heap and
2 shuffle partitions. Arrow/BLAS concurrency is capped at 2.

All engines have a common 3 GiB process-tree RSS stop threshold and 180-second
timeout. The monitor samples every 100 ms, includes the Spark JVM and can count
shared pages more than once. Allocation between samples can overshoot the
threshold before termination; this is an experiment stop rule, not an OS hard
memory limit. It preserves memory for HDFS and the desktop on the 16 GiB laptop.
Memory-limit/timeout rows are explicit outcomes, never completed query timings.
The chart shows median and min–max only for successful runs and leaves gaps at
sizes without successful measurements. Completion counts are shown alongside;
a point based on one successful repeat does not establish repeatable capacity.

OS caches are not purged: export/verification warm them, and background laptop
activity is not isolated. Reported conclusions apply to these queries, formats,
versions and budget. They do not prove a general pandas limit (batching can
change it), a universal engine ranking or a speedup from adding physical hosts.
Spark runs locally. The Spark SQL path uses no pandas-on-Spark or toPandas API.

Sources: [Spark installation](https://spark.apache.org/docs/latest/api/python/getting_started/install.html),
[the PySpark package](https://pypi.org/project/pyspark/), and the project plan's Q8/V9.

## Tests and handoff

```bash
.venv/bin/python -m unittest discover -s checks -p test_tv2_analysis.py -v
```

Tests cover hour/day boundaries, LogOn filtering, flow-only hours, causal
reference bands, regime isolation, missing observations and daily ACF. The real
day-1 smoke check compares all three engines, including Spark. Full experiments
check every successful run against the canonical results.

Data handoff: `network_hourly.parquet`, `network_acf.parquet`,
`network_metadata.json`, `scaling_results.parquet`, `scaling_results.csv`,
`scaling_metadata.json` and per-run evidence. Copy these into
`<LANL_CURATED>/tv2/` for the two view modules. Generated data and complete worker
logs stay outside Git; code and the compact report belong in the repo. The Drive
package includes sanitized worker logs, per-run JSON, screenshot evidence and
six self-contained HTML figures under `figures/` that open without a server.
