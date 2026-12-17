# V9 visual review and presentation notes

## Audience and decision

The dashboard serves a data/SIEM engineer deciding whether to keep the hourly
auth/flow refresh on one DuckDB host or move it to a physical Spark cluster.
The observed decision is to keep DuckDB for this query: the cluster did not
win at the tested 1×, 16× or 32× load points. A future refresh deadline and
one-host RAM/disk budget must be agreed before making an operational threshold.

The dashboard states this decision before the charts. The first chart compares
the two engines directly at the same 16× and 32× loads. The real 58-day
concurrency chart follows. Original engine experiments and all configuration
tables are available in collapsed evidence sections for audit, without making
the engineer decode them before seeing the decision.

## What each visible chart communicates

### Direct engine comparison

**Question:** At the measured larger loads, does adding a physical Spark worker
make the same hourly refresh faster than tuned DuckDB on one Mac?

- X: 16 or 32 time-shifted copies of the same 58-day observations. These are
  load levels, not new independent days or a prediction of future traffic.
- Y: median total process time in seconds, starting at zero. Each bar is a
  different engine setup. Blue means Mac DuckDB with eight threads; amber means
  Spark with one Mac and one Windows worker, eight executor cores in total.
- Whiskers show the observed minimum and maximum of three correct runs. They
  are neither confidence intervals nor an estimate of future variation.
- The dotted 60-second line is a proposed comparison target, not an approved
  service requirement. It should not be interpreted as a pass/fail contract.
- The title and direct labels carry the finding even when colors are not seen:
  DuckDB 17.1 versus Spark 83.8 seconds at 16×; DuckDB 33.4 versus Spark 122.1
  seconds at 32×. Spark ran correctly on both hosts but did not win.

For the “how many times slower” question, Spark/DuckDB runtime is 4.9× at 16×
and 3.7× at 32×. The ratio narrows, while the absolute time gap grows from
66.7 to 88.7 seconds. Grouped bars are the primary encoding because their
common zero baseline makes the time magnitudes easy to compare. The detailed
line chart is available for inspecting measured load levels, but connecting
two comparable larger-load points does not justify extrapolating a future
crossover.

The chart excludes the 1× comparison because the matching eight-thread DuckDB
setting was not measured there. Do not draw a line through the two bar groups
or infer where an unmeasured crossover might occur. Spark timing excludes
input staging; the mirrored 32× files use about 18.32 GiB on **each** host.

### Concurrent demand on the real snapshot

**Question:** Can one DuckDB host handle multiple simultaneous refreshes of the
real 58-day input?

X counts jobs started together (1, 2, 4, 8), and Y is time until the entire
batch finishes. Points are batch medians; whiskers show the min–max of three
batches. All 45 individual jobs returned the expected V1 aggregate hash. The
eight-job batch finished in a median 9.3 seconds. This is concurrent read
demand on one Mac, not a multi-user production workload.

## Evidence retained for review

The original day-prefix chart compares pandas, DuckDB and Spark `local[2]` on
real 1/7/15/30/58-day prefixes. It answers how the engines behaved on the
observed input; local Spark is not evidence about a physical cluster. Chart
points include completed runs only, and the outcome table shows stopped runs.
The all-configurations chart includes Mac DuckDB at 2/4/8 threads, Windows
DuckDB at 2 threads and the physical cluster. It is diagnostic evidence, not
the first chart a decision-maker must decode. The cluster's sampled RSS covers
only the Mac driver, so the dashboard does not use it to compare total cluster
RAM with single-host RAM.
At 32×, the physical cluster (122.1 s) beat the measured Windows DuckDB
two-thread baseline (168.4 s), while the tuned Mac DuckDB eight-thread baseline
(33.4 s) remained fastest. At 16×, Windows DuckDB's median was 75.5 s and the
cluster's 83.8 s. The apparent crossing of the Windows and cluster lines is
between measured load points, so its exact location is unknown. The comparison
also changes both machine count and compute budget, and the Windows standalone
input has slightly different compressed bytes.

## Link to course visualization principles

| Course concept | V9 application | Limit to state aloud |
| --- | --- | --- |
| Analysis task before encoding (slide 7) | The decision and comparison question precede the charts | The answer applies to this hourly query and measured hosts |
| Expressiveness and graphical perception (slides 7–8) | Grouped bars use length on a common zero-based scale for engine times; values are labelled directly | No data is shown as a continuous day threshold |
| Uncertainty and honest scope (slide 10) | Min–max whiskers and run counts show repeatability | Three runs, uncontrolled OS cache; min–max is not a confidence band |
| Titles, captions and restrained color (slide 11) | The title states the finding, axes carry units, two distinct colors separate setups, and the proposed line is labelled | The target is illustrative and Spark staging is excluded |
| Audience, message and hierarchy (slide 17) | Decision → direct evidence → real concurrency → expandable methods | Dashboard guidance and classroom explanation have different levels of detail |

The course's graph, map and text visualization methods are not needed for V9's
tabular benchmark results. A network graph would add a visual form without
helping this engine-choice question.

## Suggested classroom narration

1. **Set the question.** “V9 tests whether this hourly auth/flow aggregation
   still fits on one host or benefits from Spark on two physical machines.”
   State that 58 days are real and the 16×/32× load levels repeat them.
2. **Read the decision chart.** Explain X, Y, bars, whiskers, and the proposed
   60-second line. Point to 32×: 33.4 seconds on one Mac with DuckDB versus
   122.1 seconds on the Mac–Windows Spark cluster. Both engines were checked
   against the same expected output; Spark tasks completed on both workers.
3. **Show operational context.** Eight concurrent refreshes of the real
   58-day snapshot took 9.3 seconds as a batch. This supports the present
   one-host decision, while a later, heavier or different query could change it.
4. **Close with the boundary.** There is no defensible “Spark after N days”
   number from this experiment. Set a real deadline and resource budget, then
   remeasure if DuckDB misses them; include staging and duplicate storage in a
   full cluster comparison.

Detailed methods and source numbers are in
[`reports/tv2/v9-capacity-recheck.md`](../reports/tv2/v9-capacity-recheck.md).
