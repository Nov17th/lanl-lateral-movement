# Dashboard: teammate usage

The local prototype includes the example, V2 heatmap, V4 profile and a separate integration rehearsal, all using invented data. V1, V3 and V5–V9 are placeholders. See [assumptions](stage2_assumptions.md) for provisional contracts and pending team agreements.

## Run

From the repository root, activate the project's Python environment and run:

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard/app.py
```

Open the local URL printed by Streamlit. No LANL data, HDFS connection or environment variable is needed for the example. The dashboard dependencies are maintained separately so existing data-check dependencies are not changed.

## Add a view

1. Create a module under `dashboard/views/` with a `render() -> None` function. Render Streamlit content inside that function, not at module import time. See `dashboard/views/example.py`.
2. Import the module in `dashboard/app.py` and replace the appropriate `None` in `VIEWS` with `your_module.render`. Keep `st.set_page_config` in the shell, not the view.
3. Use `dashboard.style.style_figure(figure)` for Plotly charts, and render with `st.plotly_chart`. Theme settings are in `.streamlit/config.toml`; shared chart colors and layout are in `dashboard/style.py`.
4. Label the intended user, question, decision, units and time basis; handle missing and empty data explicitly. Do not treat missing coverage as zero. Use unique widget keys if views later share widgets or state.
5. Run from the repository root and verify navigation, chart labels and any empty/error state. Coordinate data schema and the view interface with TV5 before integration.

The example's slider filters a small in-memory DataFrame. `None` at hour 8 creates a visible gap; hour 3 is an observed zero. `hourly_activity()` returns a new DataFrame each time and is not a data-access API.

## V2 activity heatmap

Select **V2 · Activity heatmap** in the sidebar. Choose users or destination hosts, one or more synthetic IDs, and an inclusive relative-day range. Each cell sums successful logons at that relative hour across the selected days. Gray indicates incomplete or unknown source coverage for at least one selected day; a pale zero cell indicates complete coverage and no events. Empty entity selection shows a message. The heatmap is exploratory and does not calculate an anomaly score or working hours.

`dashboard/activity_data.py` provides `synthetic_inputs()` and `aggregate_activity(events, coverage, entity_column, entities, start_day, end_day)`; the view calls them in `dashboard/views/activity_heatmap.py`. These are provisional interfaces, not a real LANL reader. Before replacing the fixture, TV3 and TV5 must agree event fields, the successful human-logon filter, host direction, time conventions, coverage metadata, and a scalable query path. Validate aggregates and missing coverage against independently checked clean-data examples; do not commit LANL data. Keep the synthetic label until the source and its limitations are actually wired and verified.

## V4 entity profile

Select **V4 · Entity profile**, then choose a synthetic user or host and an inclusive relative-day range. The timeline shows destination hosts over relative seconds, with different marker shapes and colors for first-observed and previously observed user–destination pairs. Hover shows the user and source host; first-observed visits also appear in a table. Host profiles include both incoming and outgoing events. An empty selection period is not evidence of complete coverage.

`dashboard/profile_data.py` provides `synthetic_profile_events()` and `profile_events(events, entity_type, entity_id, start_day, end_day)`. First-observed status is computed from all supplied history before filtering; equal earliest timestamps are all marked. `dashboard/views/entity_profile.py` renders the result. The fixture is independent of V2 and is not a real-data adapter. Before connecting TV3's data, agree on entity and edge definitions, historical coverage, and a scalable query or first-seen metadata, then independently verify event order and first-visit markings. The process expander only signals where TV6's optional feature could appear; agree an actual extension contract with TV6 before implementing it.

## Integration later

Choose **Integration rehearsal (synthetic)** to select an invented alert, inspect its mock profile handoff, pass the same context to a mock spread destination, return or clear the selection. `dashboard/investigation.py` defines the provisional `InvestigationContext` and fixtures; `dashboard/views/integration_rehearsal.py` contains the demonstration. It uses V4's fixture but does not navigate to the actual V4 view, implement V3/V5, or validate the three-click target.

TV4 and TV1 should review the proposed entity type, ID and relative-second context, then agree the real V3 alert and V5 graph interfaces with TV5 before wiring views. Confirm IDs, timestamps and history semantics with TV3; TV6's optional extension points also need agreement. Replace the mock rehearsal or keep it explicitly separate when real views arrive. Keep datasets outside the repository as described in [CONTRIBUTING](../../CONTRIBUTING.md).
