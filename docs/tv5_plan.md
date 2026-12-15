# TV5 work plan: dashboard and investigation experience

This plan translates [the master plan](master_plan.md) into actionable work for TV5. Stage numbers and handoff deadlines follow that plan; calendar dates still need to be agreed by the team. The shell, V2 and V4 use synthetic data, and a separate mock handoff rehearsal is available; integration of the team's real views remains future work.

## Current progress

**Real-data integration update:** V2 and V4 now query local Parquet with DuckDB using `LANL_OUT` or `data/`. Days 1–3 are present; the supplied auth partitions include raw failures and machine accounts, so queries apply the project human-success filter but do not run the full cleaning or deduplication pipeline. The curated edge table has the documented row count and spans days 1–58, but its provenance must be confirmed with TV3. Real-data results remain provisional until the cleaned partitions, edge provenance, coverage, and independent validation are confirmed. Missing partitions and V4's 5,000-event limit are reported in the UI. The detailed historical prototype checklist below has not yet been signed off by the team.

Filtered successful-human LogOn totals for days 1, 2 and 3 match `reports/clean/auth_clean_by_day.csv`: 1,799,353, 2,100,301 and 1,777,814 respectively. This aggregate check does not establish row-level equivalence or edge provenance.

**Stage 2: prototype implemented; team acceptance pending.**

- [x] Built a local Streamlit shell with navigation for V1–V9, a shared Streamlit theme and Plotly style, and a synthetic example view. V2 and V4 were subsequently added as synthetic prototypes.
- [x] Documented provisional integration choices in [assumptions](migration_docs/assumptions.md) and setup and view authoring in the [dashboard usage guide](migration_docs/dashboard_usage.md).
- [x] Checked that the example renders and a placeholder can be selected without an app exception; `git diff --check` passed.
- [ ] Share the shell and guide with view owners and confirm they can run and integrate their own views. The current `render()` interface is a proposal, not an agreed contract.
- [ ] Agree data access, curated schemas, selection state and view-specific empty/error behavior with the relevant owners. The master plan does not specify the exact schema or the V3 → V4 → V5 handoff.

**Stage 3: V2 prototype implemented with synthetic data; real-data integration and acceptance pending.**

- [x] Added a user/destination-host × relative-hour heatmap, inclusive day and entity filters, DuckDB aggregation, and an explicit incomplete-coverage state using invented events and coverage.
- [x] Documented the provisional event, time and coverage contract and teammate usage in the handoff documents.
- [x] Checked aggregation boundaries, zeros and incomplete coverage with automated tests; exercised user, host and empty-selection states in Streamlit.
- [ ] Agree the clean-data schema, filters, time and coverage semantics with TV3; connect a scalable real-data source and compare selected cells with independently checked clean-data aggregates.
- [ ] Review V2 with the team and validate the relevant lesson 9 design criteria. Synthetic values do not establish the project's Q2 findings.

**Stage 4: V4 prototype implemented with synthetic data; real-data integration and acceptance pending.**

- [x] Added user and host timelines, relative-day filtering, first-observed user–destination markers and a first-visit table; first-observed status uses all supplied history before filtering.
- [x] Added a placeholder for TV6's optional process view and documented the proposed curated-event and extension assumptions.
- [x] Verified chronological order, history outside the selected window, tied timestamps, host direction and empty results with automated tests.
- [ ] Agree curated schema, first-seen semantics and historical coverage with TV3; connect real data and independently verify event order and first-visit marks.
- [ ] Agree a process extension contract with TV6, and agree cross-view selection with TV4 and TV1. The placeholder does not implement those integrations.

**Stage 5: integration preparation started; real views and team agreement pending.**

- [x] Added a separate synthetic rehearsal that carries a proposed entity and relative-time context from a mock alert through a profile handoff to a mock spread destination, with replacement and clearing of the selection.
- [x] Documented the provisional context, fixture and unresolved contracts for TV1, TV3 and TV4 in the handoff documents.
- [ ] Obtain and integrate V1, V3, V5, V8 and V9 from their owners; agree the actual handoff and verify entity/time preservation with representative data. V2 and V4 still need TV3's real data and acceptance.
- [ ] Confirm the actual V3 → V4 → V5 flow and click count with its owners in Stage 6. The rehearsal is not the real investigation flow.

**Next:** share the handoff documents with view owners and integrate their deliverables as they become available; retain the synthetic rehearsal until the real interfaces are agreed.

## Goal and scope

Help an SOC analyst move from a prioritized alert to a user or host profile and then to a time-aware spread graph (V3 → V4 → V5, targeted within three clicks). Own the Streamlit shell and shared visual style, Q2's activity heatmap (V2), the entity profile (V4), integration, and a design review of all available views. Each view must identify its user, question and decision.

The minimum submission includes V1–V5 and V7–V9. V6, the V4 process tab and the extra ML curve on V7 are standard-scope additions that can be cut independently if late. Do not block the minimum app on them.

## Work by stage

| Stage | TV5 work and deliverable | Dependencies and acceptance |
|---|---|---|
| 2: foundation | **Prototype implemented; acceptance pending.** Local Streamlit shell, shared Plotly style, navigation and a synthetic example view are available. | Agree on a view interface, data access, selection state, theme and error/empty states with the team. Confirm each owner can run their view in the shell without real data. |
| 3: curated layer | **Synthetic V2 prototype implemented; real-data acceptance pending.** User or destination-host × relative-hour heatmap helps an analyst select activity for investigation. | Receive TV3's clean data and dictionary; agree on entity, time and count definitions. Check a few real-data cells against source aggregates and validate missing coverage with TV3. |
| 4: features and scoring | **Synthetic V4 prototype implemented; real-data and team acceptance pending.** A selected user or host's timeline highlights first-observed user–destination visits. | Receive TV3's curated tables and definition of first visit. Independently verify real event order and first-visit marks; agree the profile interface with TV6 for the optional process tab. |
| 5: alert review | **Preparation underway.** A synthetic handoff rehearsal exercises a proposed selection context. Prepare integration of V1, V2, V3, V4, V5, V8 and V9 as owners deliver them. | TV4 owns V3 and TV1 owns V5. Agree real navigation and fixtures with owners; verify entity and time context across the real views. |
| 6: integration and review | Integrate the views, connect V3 → V4 → V5, and review each available view against the course's lesson 9 design checklist. Write the user, question and decision for each view and send specific corrections to its owner. | Integrate finished views first. TV4 hands V7 to TV5 and TV6 by end of day 2; TV6 hands the optional process tab and ML curve to TV5 by end of day 3. Test the investigation flow and its empty/error cases with the owners. |
| 7: report and presentation | Capture each step of the three-click flow; write the visualization chapter, nine view use cases and Q2 section; prepare 3–4 slides. | Start writing in stage 6 and deliver report and slides to TV2 and TV1 by end of stage 7 day 1. Owners review their view use cases. Present for about three minutes; screenshots are used during the presentation, with the app ready afterward if requested. |

The master plan estimates 9, 5, 5, 6, 4 and 7 hours for TV5's six assigned steps respectively (36 hours total). These are estimates, not deadlines.

## Integration agreements to settle early

- **With TV3:** agree on clean and curated table locations, schema, entity identifiers, time units, coverage and first-visit semantics; obtain a small representative fixture and expected results. Use curated data for the app once available.
- **With all view owners:** publish the shell, theme and a documented callable interface, including inputs, returned selection and how a view reports unavailable data. Agree on paths and versions rather than assuming a schema that does not yet exist.
- **With TV4 and TV1:** agree on an alert selection containing entity type and ID plus event time, and on what V5 needs to start its time-aware graph. Verify that a selected alert opens the correct profile and graph; count the actual clicks together.
- **With TV6:** agree on the V4 extension point and host/time context for the process tab, and coordinate the optional V7 curve with TV4. Process names are anonymized; interpret them as rare or first-seen identifiers, not known executables.
- **With TV2 and TV1:** hand off report text, reproducible screenshots and slides on the specified schedule; use the shared LaTeX and Beamer frameworks when available.

These interfaces are proposed coordination points, not established repository APIs. Record the final agreement with the respective owners before implementation.

## Interpretation and review

- LANL time is relative, not a real calendar date. Label derived hours and any inferred working-hours baseline explicitly.
- The investigated red-team activity mostly occurred during inferred working hours. V2 should support exploration, not imply unusual hours alone detect this campaign. V4 should make first visits prominent; TV4 will measure the contribution of the unusual-hour feature in Q6.
- Authentication data supports the spread graph. Flow coverage is full on days 1–15, reduced on days 16–23 and nearly absent afterward; do not present missing flow as zero activity or as confirmation of an individual login. Red-team labels are incomplete, so an unlabeled event is not automatically benign.
- For each view check labels, units, scales, legends, color accessibility, context, filters, missing/empty states and whether its intended decision is supported. Review with its owner against the actual lesson 9 checklist when available; document issues and retest fixes.

## Definition of done

- The minimum views run together locally on agreed data, with optional views clearly identified or omitted if deferred.
- A representative alert carries the correct entity and time through V3 → V4 → V5 within the agreed three-click target; owners verify the result against source data.
- V2 and V4 have checked aggregates and event markings, readable labels, and explicit coverage and interpretation limits.
- View owners have reviewed their use cases and design findings; screenshots, Q2 and visualization report text, and slides have been handed off.
