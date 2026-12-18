# Dashboard integration handoff

This document describes the current TV5 changes and what the other view owners need to agree or supply. The V3 → V4 → V5 flow remains unconnected; the synthetic rehearsal is not an integrated alert workflow.

## Dashboard shell update

- The dashboard now uses a fixed top bar based on `docs/topbar_mockup.py`. It contains compact navigation for every V1–V9 view plus Example and Rehearsal, the simulated day/hour, Play/Pause, and a time-settings popover. The navigation scrolls horizontally when space is tight. The Streamlit header is hidden in the dashboard shell, and the main content starts below the bar. Standalone views retain the regular `clock.header()` layout.
- `dashboard.app.NAV` maps the short top-bar labels to the existing `VIEWS` keys. View owners can keep their existing render functions and call `dashboard.clock.ensure()` for the clock; no new clock or navigation widget belongs inside a view. When integrating a new view, replace its `None` in `VIEWS` and keep its NAV mapping in sync.
- V5's chart scroll/flash offset and sticky list now account for the fixed bar height. If a view adds sticky controls, anchor them below `--lanl-bar-height` and check narrow screens where the bar wraps to two rows. The shell styling uses Streamlit's DOM classes, so review it after Streamlit upgrades.
- V2, V4 and V5 now resolve an unset `LANL_OUT` to this repository's `data/` directory through `dashboard.lanl_data.data_root()`. An explicit `LANL_OUT` still overrides it. V5 still needs `analysis/spread/remote_logon.parquet` under that root; the default path does not build the file.

## What changed

- The shell draws the shared simulated clock once. V2 and V4 query authentication events at or before its cutoff and obtain entity choices from curated edges observed by then. The clock starts at day 1 00:00; moving it backward must not reveal later events. Overview and evaluation views may instead show a clearly labeled full period.
- V4 identifies the first observed **remote** user-to-destination login by taking `min(first_time)` across `curated/edge.parquet` rows for `(src_user, dst_comp)` where `NOT is_local` and `first_time <= now`. Local logons are separate, tied first timestamps are all marked, and a remote event with no matching edge has unknown status. This matches the definition in `docs/data_dictionary.md` and the remote-logon logic in `analysis/spread.py`; it is not proof of attack or of the first-ever visit.
- V4 shows the latest 5,000 selected events at or before the clock, sorted chronologically. When truncated, earlier events—including first remote visits—may be absent from the chart and table. V2 and V4 report missing day partitions; a present partition does not establish complete coverage.

## Decisions and inputs needed

| Owner | Requested handoff |
| --- | --- |
| **TV3** | Provide or confirm verified clean-auth partitions and matching curated `edge.parquet`, including their build, day coverage and history. V4 expects `src_user`, `src_comp`, `dst_comp`, `is_local` and `first_time`. The locally supplied `clean/auth` files previously inspected contained raw failures and machine accounts. V2/V4 apply the human-success predicate at query time, but do not implement the complete cleaning or deduplication pipeline. Edge-file completeness is not automatically verified. |
| **TV4 and TV1** | Agree the V3 → V4 → V5 selection contract: entity type and ID, flagged period, alert-availability time, and behavior when a different alert is selected or the clock moves backward. Supply representative fixtures with expected values. V5 currently interprets `InvestigationContext.time_seconds` as the first second of a flagged hour and derives alert availability; V3's actual contract is not yet present or agreed. |
| **TV1 and TV4** | Compare representative first-remote-visit results across V4, spread analysis and scoring, including local-before-remote events, ties and incomplete history. Agree whether to extract a shared implementation. |
| **TV6** | Agree the V4 process-tab interface and the V6 selection, time cutoff and shared spread-analysis contract before integrating those optional views. |
| **All investigation view owners** | Use `dashboard.clock.ensure()` to read the shell's clock; ensure event data, selections and derived values respect `time <= now`, including after the clock moves backward. Avoid drawing a second independent clock. Review the actual cross-view handoff when each view is delivered. |

## Integration checks still required

1. Validate V2 counts and V4 first-remote markings against independently checked clean data and confirmed edge history.
2. Integrate the real views as they are delivered; verify correct entity and time propagation, unavailable-data states, changing selections and backward clock movement. Measure the three-click target with the actual workflow.
3. Assess query performance under the running clock and agree a cache and invalidation strategy. The current V2/V4 queries can rescan data on reruns.
4. Review each completed view with its owner for its user, question, decision, labeling, coverage and design. Keep red-team labels in explicitly identified evaluation uses.
