# Dashboard integration handoff

This document describes the current TV5 changes and remaining team handoffs. V3 now routes selected alerts directly to V4, V5 and V6. The navigation and context flow are tested with synthetic inputs; validation against matching team data remains pending.

## Current `minhvh-dev` integration repair

- The shell now renders `NAV` as a horizontal segmented selector and opens **Master** by default. Master has Monitor, Dataset intelligence, and All workspaces sections. Every workspace has a return button to Master. The former radio-only shell omitted Master, so users could not open Monitor.
- The **Display** popover offers **Current** and **Previous GUI** per browser session. Current uses the newer segmented workspace navigation and adaptive dashboard CSS/charts. Previous GUI restores the earlier horizontal radio navigation, `main` V1–V9 labels, and light Plotly chart style; Master remains in the choices. Switching presets preserves the selected view and shared clock. The earlier preset follows the browser's native Streamlit theme for widgets; it does not reproduce the old application pixel-for-pixel. Please confirm the team's final 19/12 naming list if it differs from `main` before taking report screenshots.
- `dashboard.spread_data.data_root` is available again through `dashboard.lanl_data.data_root`, which defaults to repository `data/` when `LANL_OUT` is unset. This fixes the V5 and Master calls. An explicit `LANL_OUT` still overrides the default.
- Master user alerts call V3's three-argument queue. Master target-host alerts use a separate destination-host queue built from `alerts_host_day.parquet` and `alerts_host_hour.parquet`; source-host V3 alerts are not silently treated as target-host alerts. The local export lacks `alerts_host_hour.parquet`, so Monitor reports that input as unavailable until TV4 supplies it. TV4 should confirm the `score_host_q3` schema and expected first-crossing rows with a matching export.
- V3 selected rows now expose direct Profile, Spread, and Communities actions. Each action stores the selected entity and first second of its alert hour, enables follow mode, and changes the shell view. The old single button only stored context and stranded the analyst in V3.
- Verification: `python -m unittest tests.test_alert_handoff tests.test_investigation tests.test_spread_graph tests.test_spread_graph_soc tests.test_dashboard_shell tests.test_overview tests.test_master_monitor tests.test_alert_queue_soc tests.test_appearance`. The local host-hour file is absent, so its queue is verified with a synthetic first-crossing fixture, not a real-data count.

## Alert handoff phase — ready for manual review

- Select an account or target-host row in V3, then choose **Open profile**, **Trace spread**, or **Explore groups**. A button callback stores the context and switches the shell's navigation to V4, V5 or V6. The selected destination follows the newly selected alert even if its alert-follow toggle was previously off.
- The shared contract is `InvestigationContext(entity_type, entity_id, time_seconds)`: `time_seconds` is the first second of the flagged hour, and the alert becomes available at that hour's end. Selection does not move the simulation clock. V4 now applies the same availability guard as V5/V6 when the clock moves backward.
- V4 follows the selected entity while its **Start from the alert selected in the alert queue** toggle is on. Turning it off restores manual browsing. The default start day includes the team's 24-hour lookback; V4 queries whole days from that start through the current clock cutoff, rather than an exact 24-hour window. Each alert has its own start-day widget state. Missing entities are reported instead of silently selecting another entity.
- V4's existing process section follows the profile entity and days. TV6's process reader still applies the shared clock cutoff and the completed 10-minute process window.
- Run `python -m unittest tests.test_alert_handoff tests.test_investigation tests.test_dashboard_shell` for fixture checks. The handoff tests use the real shell and destination render entry points, with synthetic selections and mocked data readers. They do not validate TV4's actual alert scoring or the full Parquet data chain.
- Manual review with team data: select a user alert, open each destination, repeat with a host alert, return to V3 and select another alert, then move the clock before its availability time. Confirm that the profile is blocked until the alert is available and that an explicit **Set the clock to the alert** action restores it. Check manual V4 browsing with alert-follow turned off.
- Remaining local dependencies: TV4 alert products in `tv4/`, matching clean/curated data, and TV6 process/group products. The current local spread file covers days 1–3. The next phase addresses V1 sidebar controls and inconsistent default data paths across the newly merged views.

## Dashboard shell update

- The shell has a horizontal selector for Master, V1-V9, Example, and Rehearsal. The shared simulated day/hour, Play/Pause, and time settings remain in the header. The Display popover sits beside navigation.
- The NAV mapping connects short labels to existing view renderers. View owners can keep their render functions and use the shared clock.
- An unset LANL_OUT resolves to the repository data directory; an explicit LANL_OUT overrides it. V5 still requires the remote_logon.parquet export.

## What changed

- V4 host profiles now query remote direction totals from day 1 through the shared clock, independent of the timeline Start day and its 5,000-row display cap. The host card distinguishes incoming logons/source hosts from outgoing logons/destination hosts and shows outbound NTLM share. The outbound-account table lists each account's first observed use from the host and its most frequent remote-logon source on complete days before the clock's current day; missing prior partitions yield `Unknown` rather than an inferred familiar machine. Tied source machines are listed together. The timeline offers an incoming/outgoing/local filter and includes `auth_type` in hover. TV3 should confirm the day-4 C17693/C148 counts against a matching deduplicated clean-auth build; local days 3–4 are absent here. These displays are context only and do not feed V3 scoring.
- V2 now separates `day 1 .. Start day-1` history from `Start day .. shared clock`, using the same human-success LogOn predicate for both. Two aligned panels share a count scale; the evidence table reports both counts per entity-hour, and outlined current cells had a known historical zero. Missing historical partitions make novelty unknown rather than zero. `Start day = 1` has no history. TV3 should validate both windows against a single clean-auth build before the team uses the U1723/U748 day-4 example in the report.
- The shell draws the shared simulated clock once. V2 and V4 query authentication events at or before its cutoff and obtain entity choices from curated edges observed by then. The clock starts at day 1 00:00; moving it backward must not reveal later events. Overview and evaluation views may instead show a clearly labeled full period.
- V4 identifies the first observed **remote** user-to-destination login by taking `min(first_time)` across `curated/edge.parquet` rows for `(src_user, dst_comp)` where `NOT is_local` and `first_time <= now`. Local logons are separate, tied first timestamps are all marked, and a remote event with no matching edge has unknown status. This matches the definition in `docs/data_dictionary.md` and the remote-logon logic in `analysis/spread.py`; it is not proof of attack or of the first-ever visit.
- V4 shows the latest 5,000 selected events at or before the clock, sorted chronologically. When truncated, earlier events—including first remote visits—may be absent from the chart and table. V2 and V4 report missing day partitions; a present partition does not establish complete coverage.

## Decisions and inputs needed

The local `data/tv4` export inspected on 18 December has `reason_text` in the user-day table but not in either user-hour table, and has no `alerts_host_hour.parquet`. V3 now shows "Unavailable in this hourly export" for missing alert-hour reasons instead of crashing. TV4 should supply matching current hour exports (including `reason_text`) before the reason column and target-host queue can be reviewed with real data. Do not substitute a day-level reason: it may describe an hour after the alert.

The local `data/tv4/eval_q6_curves.parquet` also uses an older Q6 schema: it lacks `threshold_min`, `threshold_max`, `n_early_only`, and minute-resolution latency fields. V7 now displays available metrics, converts its hour-resolution latency to minutes with a warning, and omits unavailable statistics. TV4 should provide a matching current evaluation export before the threshold range, early-only count, and precise latency are used for review.

| Owner | Requested handoff |
| --- | --- |
| **TV3** | Provide or confirm verified clean-auth partitions and matching curated `edge.parquet`, including their build, day coverage and history. V4 expects `auth_type` in clean authentication rows and `src_user`, `src_comp`, `dst_comp`, `is_local` and `first_time` in the edge table. The locally supplied `clean/auth` files previously inspected contained raw failures and machine accounts. V2/V4 apply the human-success predicate at query time, but do not implement the complete cleaning or deduplication pipeline. Edge-file completeness is not automatically verified. |
| **TV4 and TV1** | Validate the implemented first-second-of-flagged-hour contract against representative real alerts and spread results. Supply matching alert products and expected entity/time values, including a changed selection and a backward clock move. |
| **TV1 and TV4** | Compare representative first-remote-visit results across V4, spread analysis and scoring, including local-before-remote events, ties and incomplete history. Agree whether to extract a shared implementation. |
| **TV6** | V4 process evidence, V6 and the V7 ML overlay are merged. Supply matching process/group/ML products and manifests, then validate user-to-host selection and completed process windows with the real V3 handoff. |
| **All investigation view owners** | Use `dashboard.clock.ensure()` to read the shell's clock; ensure event data, selections and derived values respect `time <= now`, including after the clock moves backward. Avoid drawing a second independent clock. Review the actual cross-view handoff when each view is delivered. |

## Integration checks still required

1. Validate V2 counts and V4 first-remote markings against independently checked clean data and confirmed edge history.
2. Integrate the real views as they are delivered; verify correct entity and time propagation, unavailable-data states, changing selections and backward clock movement. Measure the three-click target with the actual workflow.
3. Assess query performance under the running clock and agree a cache and invalidation strategy. The current V2/V4 queries can rescan data on reruns.
4. Review each completed view with its owner for its user, question, decision, labeling, coverage and design. Keep red-team labels in explicitly identified evaluation uses.
