# Dashboard assumptions (Stages 2–5)

These assumptions make TV5's shell and V2 prototype usable before the other members' work is ready. They are proposals for integration, not agreements or descriptions of completed teammate work. The [master plan](../master_plan.md) is the source of project scope and ownership.

| Area and owner | Working assumption and basis | When to revisit |
|---|---|---|
| TV2 storage | The shell runs locally without HDFS. The plan puts raw and clean in HDFS and reproducible curated data alongside the dashboard; teammates can copy data locally. | When TV2 publishes storage access and TV3 publishes curated tables. |
| TV3 data | Clean and curated schemas, paths, data types, and availability are not yet specified. V2 uses the provisional synthetic contract below; no production reader or first-visit definition is assumed. | Agree on the dictionary, coverage and table contracts with TV3 before connecting real data or implementing V4. |
| Team views | Each owner can supply a Python `render()` function using Streamlit; a central registry connects views to navigation. This is a proposed shell interface, not a master-plan requirement. | Confirm with all view owners before integrating their work. |
| TV4 alerts, TV1 spread graph, TV5 profile | The eventual V3 → V4 → V5 flow will need an entity type, identifier and relative event time. The rehearsal implements a proposed mock context only; the real schema, selection mechanism and click count are not agreed. | Agree and validate with TV4 and TV1 in stages 5–6. |
| TV6 extensions | V6, a process tab in V4 and an additional ML curve in V7 are optional per the plan. Their interface cannot be inferred before V4 and V7 exist. | Agree with TV6 and TV4 when those views are available. |
| Mock data | Example hourly counts are invented in code, including one missing hour and one observed zero. They are not LANL samples, baseline estimates, red-team results or an implementation of V1. Relative hours are only example labels. | Replace the example with owner-provided views; never use its numbers as evidence. |
| Style and dependencies | A light Streamlit theme and shared Plotly helper provide a starting point for readability. Dashboard dependencies are separate from the existing pinned check dependencies. | Review accessibility and compatible versions with the team when views are integrated. |

## V2 provisional synthetic contract

- Input events represent already-cleaned, successful human `LogOn` events. Each invented row has `time_seconds` (positive integer, seconds since dataset start), `user_id`, and `dest_host`. A host means the **destination** of the authentication, not the source. The plan calls for human logons and a user/host heatmap, but does not fix these field names or host direction.
- Time bucketing follows the existing checks: relative day is `(time_seconds - 1) // 86400 + 1`, hour within that day is `((time_seconds - 1) // 3600) % 24`. These are not wall-clock hours. Day ranges are inclusive; counts sum the selected days for each entity and hour.
- Coverage is a separate synthetic table with one `day`, `hour`, `covered` boolean per source hour, shared by all entities. An absent or false coverage record means unknown, not zero. A cell is unknown if **any** selected day lacks coverage for that hour; otherwise an absent event is a zero. Actual completeness, coverage granularity and semantics require TV3's confirmation. Do not infer completeness merely from a missing event.
- The small fixed fixture, two-day filter, and 12-entity display cap support demonstration, not an estimate of production scale. Real data will need a bounded, queryable source and agreed filtering; the current UI deliberately has no real-data connection.
- Raw counts help select an entity for investigation; they are not a baseline, anomaly score, or evidence that an hour is unusual. The campaign's working-hours finding in the plan cannot be inferred from synthetic data.

No reliable assumption can yet establish a real clean or curated schema, trustworthy coverage metadata, or the exact investigation handoff. Those require the named owners' eventual agreements.

## V4 provisional synthetic contract

- The invented curated event table contains one successful human logon per row: positive relative `time_seconds`, `user_id`, `source_host` and `dest_host`. The actual table names, keys, clean filters, provenance and data access are unknown and require TV3's agreement. V4's fixture is independent of V2's demonstration fixture and must not be compared as if both represented one dataset.
- A user profile includes that user's events. A host profile includes logons with that host as either source or destination; each event appears once, including a self-logon. The plot's row is always the destination host, while hover and the first-visit table show the source and user.
- The plan mentions first visits and a curated edge table but does not specify its exact schema. For this fixture, a first visit means the earliest **observed** timestamp for the `(user_id, dest_host)` pair in the entire supplied history, calculated before the display's day filter. If events tie at that second, each is marked first observed because their order is unknown. Real history may be incomplete and timestamps may tie; this is not proof of an actual first-ever visit or an attack. TV3 must confirm the production edge definition and historical coverage before replacement.
- Inclusive relative days use the same one-based seconds convention as V2. An empty result does not establish source coverage. The fixture is small and is processed in memory; production requires a bounded query against a source that preserves prior history or supplies trusted first-seen metadata.
- The process expander is a placeholder only. TV6's process-tab inputs, time window, host selection and extension interface cannot yet be determined reliably. Navigation between the real V3, V4 and V5 is not implemented and needs agreement with TV4 and TV1.

## Stage 5 handoff rehearsal

- `InvestigationContext` proposes `entity_type` (`user` or `host`), `entity_id` and positive integer `time_seconds` using the one-based relative-seconds convention. The master plan specifies the investigation flow, not this interface; it is a proposal for TV4, TV5 and TV1 to review, not an agreed production API.
- Two invented alert selections refer to the independent V4 synthetic event fixture. The rehearsal keeps their context in Streamlit session state while moving between a minimal profile table and a mock spread destination. This does not represent scoring, graph construction, the complete V4 view, or production navigation. Starting another mock alert replaces the prior context; clearing it removes the selection.
- No sensible assumption establishes V3's actual alert schema, V5's graph input, direction, time window or prior-history policy. TV4 and TV1 must define and validate them; TV3 must confirm entity and time semantics. The rehearsal's clicks do not demonstrate the master plan's three-click acceptance target.
