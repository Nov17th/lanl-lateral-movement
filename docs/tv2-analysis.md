# TV2 B5/B6: V1 rhythm and V9 scaling

Both views follow TV5's `render()` contract and shared Plotly style from
`minhvh-dev` commit `ade9241`. The shared style/config are retained unchanged.
TV5 registers `dashboard.views.network_rhythm.render` as V1 and
`dashboard.views.scaling.render` as V9 in the shared `dashboard/app.py` registry.
Both view modules and all chart text use English.

## Reproduce from the shared store

Start Docker and the HDFS cluster using [the runbook](hdfs.md). Run these commands
from the repository root; keep both exported inputs and derived tables outside
Git. The metadata directory contains TV2's pinned raw and clean receipts.

```bash
.venv/bin/python -m pip install -r requirements-tv2.txt -r requirements-dashboard.txt
set -a
source .env
set +a
TV2_CURATED="${LANL_CURATED:-$LANL_OUT/curated}/tv2"
.venv/bin/python pipeline/export_tv2_inputs.py \
  --metadata-dir ../lanl-data --dest ../lanl-data/tv2-inputs
.venv/bin/python analysis/network_rhythm.py \
  --inputs ../lanl-data/tv2-inputs --out "$TV2_CURATED"
.venv/bin/python analysis/run_scaling.py \
  --inputs ../lanl-data/tv2-inputs --out "$TV2_CURATED" \
  --repeats 3 --rss-limit-gib 3 --timeout 180
.venv/bin/python analysis/export_tv2_figures.py --data "$TV2_CURATED"
```

After TV5 integrates the two views into the shared app, start that app:

```bash
.venv/bin/python -m streamlit run dashboard/app.py \
  --server.address 127.0.0.1 --server.port 8502 \
  --browser.gatherUsageStats false
```

The app/registry belongs to TV5 and is not duplicated on this branch. The data
reader uses `<LANL_CURATED>/tv2/` when the optional override is set, otherwise
`<LANL_OUT>/curated/tv2/`. With neither variable set, the local fallback is the
sibling `lanl-data/curated/tv2/` directory. The standard team layout needs only
`LANL_OUT`; the storage laptop keeps explicit overrides for its existing split
raw/clean/curated layout. No existing data needs to be moved.

Install base, TV2 and dashboard requirements together. `requirements-tv2.txt`
adds only statsmodels, PySpark and psutil to the base requirements; Streamlit and
Plotly belong to `requirements-dashboard.txt`, while the team pins PyArrow in
the base requirements at merge time. Java 17 or newer is needed for the pinned
Spark release; the measured run used Java 21. Spark binds locally.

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
  hour, up to four previous weeks at the same relative hour, position in the
  7-day cycle and collection regime enter its reference band. For day 15
  at hour 10, the history contains day 1 and day 8 at hour 10. Days 1–7
  show observed activity, with the first comparisons available from day 8.
  The half-width is max(3×1.4826×MAD, 30%×median), with the lower bound clipped
  at zero. The 30% floor applies at every history length.
  Comparisons with 1–2 previous matching weeks carry a Limited history label
  in the review table and marker hover text.

The band is descriptive, not a fitted confidence interval or an attack score.
It does not require a supposedly benign training period; potential attacks can
be present in the history. Baselines are computed before display filters and
never use future values. When coverage changes at day 16, previous full days
are not mixed with partial days to explain the collection drop as unusual
network activity. Hours with no prior weekly match retain NULL bounds.
After a flow coverage change, the reference waits for a weekly match within
the new coverage regime. Cycle positions are relative to the anonymized data.
The dashboard recalculates the reference columns using this method when
loading a package produced by an earlier version.

V1 displays auth on days 1–58 and flows on days 1–23. Run-sequence plots show
actual counts plus the reference band. The hour-of-day profile uses the median
over selected days. Peaks refer to anonymized relative hours, not a reconstructed
calendar, timezone or verified office schedule.

V1 follows the shared simulated clock. An hourly total becomes visible when
`(hour_bin + 1) * 3600 <= clock_value`. At day 2 10:00 the latest visible
total covers day 2 09:00–10:00. The initial day 1 00:00 state shows an empty
message. Rewinding the clock removes later observations from every chart and
the review table. Controls above the charts select a metric and start day, with the end
following the clock. Flow count and bytes retain separate collection periods
for days 1–15 and 16–23.

Review markers and rankings start on day 15 after a two-week warm-up.
Observed values and available reference bands remain visible during the
warm-up, with an explicit status message on the dashboard.
From day 15, small dots mark every completed hour above its reference upper bound. Large
rings identify the top five table entries, ranked by the amount above that
bound and limited to one hour per day. These elevated periods guide a review
of source hosts, destinations and logon paths. The hour-of-day profile takes medians over
the visible completed hours and leaves unavailable hours empty. The ACF chart
recomputes from the completed prefix of the selected collection period.
The shared live-chart component updates all three figures in place as the
clock advances. The dashboard dependencies include statsmodels for the ACF calculation.

`network_acf.parquet` contains metric/regime/lag/ACF/sample-size rows, keyed by
`metric, regime, lag_hours`. Auth uses all 58 days. Flows are split into full
days 1–15 and partial days 16–23, preventing the collection change from being
treated as one stationary series. Lags stop at min(168, number of hours/2);
the short partial segment cannot support the displayed 7-day lag. ACF is
stored for the full named segment. The live view recomputes the completed
prefix as the clock advances, independently of the Start day control.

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

## Q8 / V9 capacity recheck (16–17 Dec 2026)

The original three-engine chart only tests Spark `local[2]`. To check whether
one host is still sufficient, a separate experiment measures concurrent DuckDB
refreshes on the unchanged real 58-day input. A second experiment measures 1×,
2×, 4×, 8×, 16× and 32× materialized, time-shifted copies of the 58-day snapshot. Copies
are explicitly synthetic load levels, not new LANL days. The projected 1×
baseline uses the same file schema as larger load levels. Both experiments
verify a complete output hash for every successful run and keep data outside
Git. See [the measurements and decision](../reports/tv2/v9-capacity-recheck.md).

```bash
.venv/bin/python analysis/run_v9_capacity.py \
  --inputs ../lanl-data/tv2-inputs \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-capacity-20261216 \
  --fanouts 1 2 4 8 --repeats 3
.venv/bin/python analysis/make_v9_scale_inputs.py \
  --source ../lanl-data/tv2-inputs \
  --out ../lanl-data/v9-scale-inputs --copies 8 --min-free-gib 25
.venv/bin/python analysis/run_v9_scale.py \
  --inputs ../lanl-data/v9-scale-inputs \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-scale-duckdb-20261216 \
  --copies 1 2 4 8 --engines duckdb --repeats 3
.venv/bin/python analysis/make_v9_scale_inputs.py \
  --source ../lanl-data/tv2-inputs \
  --out ../lanl-data/v9-scale-inputs-32 --copies 32 --min-free-gib 35
.venv/bin/python analysis/run_v9_scale.py \
  --inputs ../lanl-data/v9-scale-inputs-32 \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-scale-mac-16-32-20261217 \
  --copies 16 32 --engines duckdb --repeats 3
.venv/bin/python analysis/run_v9_scale.py \
  --inputs ../lanl-data/v9-scale-inputs-32 \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-tune-mac-t4-20261217 \
  --copies 16 32 --engines duckdb --repeats 3 \
  --duckdb-threads 4 --duckdb-memory-gib 4 --duckdb-temp-gib 4 \
  --rss-limit-gib 10
.venv/bin/python analysis/run_v9_scale.py \
  --inputs ../lanl-data/v9-scale-inputs-32 \
  --hourly ../lanl-data/curated/tv2/network_hourly.parquet \
  --out ../lanl-data/curated/tv2/v9-tune-mac-t8-20261217 \
  --copies 16 32 --engines duckdb --repeats 3 \
  --duckdb-threads 8 --duckdb-memory-gib 4 --duckdb-temp-gib 4 \
  --rss-limit-gib 10
```

Copy the two results Parquet files and their metadata JSON files from the
dated output folders into `<LANL_CURATED>/tv2/` to show the new sections in V9.
The optional new view products are `capacity_results.parquet`,
`capacity_metadata.json`, `scale_results.parquet`, `scale_metadata.json`,
`tuned_scale_results.parquet`, `tuned_scale_metadata.json`,
`windows_scale_summary.parquet`, `windows_scale_metadata.json`,
`spark_cluster_results.parquet`, `spark_cluster_metadata.json`,
`three_config_results.parquet`, and `three_config_metadata.json`.
A physical Spark cluster with one Mac and one Windows worker was measured at
1×/2×/4×/8×/16×/32×. All 18 runs matched the expected hash and used both workers.
The [three-configuration results](tv2-v9-three-config.md) compare all six
levels with four-thread DuckDB and four-core Spark on one Mac, with 54 correct
runs in total. One Mac running DuckDB was faster at every measured level.
The [cluster runbook](tv2-spark-cluster-benchmark.md)
records the mirrored-input setup and reproducible command. The Windows host
was also tested separately with DuckDB at 1×/8×/16×/32×; the Mac 4/8-thread
tuning results are in the V9 capacity report. The
60-second reference in V9 is an illustrative proposed target; the team has
not yet agreed on an operational refresh deadline. The
[Windows single-host runbook](tv2-windows-v9-benchmark.md) lists the portable
1× projected input, checksums and commands for the separate 16 GB machine.
The [V9 visual review and narration notes](tv2-v9-visual-story.md) explain
what each chart shows and how to present its conclusion and limits in class.
The [visual handoff package](https://drive.google.com/file/d/1e5KcKHS_4iYsyYTYHLTluaAvwtu6DweM/view?usp=drivesdk)
contains two self-contained HTML figures and those notes.

## Tests and handoff

```bash
.venv/bin/python -m unittest discover -s tests -p test_tv2_analysis.py -v
```

Tests cover hour/day boundaries, LogOn filtering, flow-only hours, causal
reference bands, regime isolation, missing observations and daily ACF. The real
day-1 smoke check compares all three engines, including Spark. Full experiments
check every successful run against the canonical results.

Data handoff: `network_hourly.parquet`, `network_acf.parquet`,
`network_metadata.json`, `scaling_results.parquet`, `scaling_results.csv`,
`scaling_metadata.json` and per-run evidence. Copy these into
`<LANL_OUT>/curated/tv2/` (or `<LANL_CURATED>/tv2/` with an override) for the two view modules. Generated data and complete worker
logs stay outside Git; code and the compact report belong in the repo. The Drive
package includes sanitized worker logs, per-run JSON, screenshot evidence and
six initial self-contained HTML figures under `figures/` that open without a
server. The exporter adds a V9 concurrency figure and a direct engine-choice
figure when the later capacity and cluster products are present.

## Pre-merge compatibility update (15 Dec 2026)

The English views retain the measured 14 Dec data and benchmark results. The
standalone TV2 app was removed; TV5 owns the shared app registry. Automated
tests live in `tests/`, and the data reader now supports the team's `LANL_OUT`
layout as well as the storage laptop's explicit overrides. Historical benchmark
metadata continues to record PyArrow 26.0.1, the version actually used then;
changing dependency ownership does not rewrite that experiment's provenance.
