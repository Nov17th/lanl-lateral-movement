"""V2: explore clean successful authentication counts by entity and hour."""

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import streamlit as st
from dashboard.ui import view_header

from dashboard import clock
from dashboard.lanl_data import available_days, data_root, entities, hourly_counts
from dashboard.style import AMBER, HEATMAP, style_figure
from dashboard.appearance import themed_text
from dashboard.ui import navigate


def _matrix(activity: pd.DataFrame, selected: list[str]) -> pd.DataFrame:
    return activity.pivot(index="entity", columns="hour", values="login_count").reindex(
        index=selected, columns=range(24)
    )


def _figure(history: pd.DataFrame | None, recent: pd.DataFrame, normalized: bool,
            kind: str, start_day: int, end_day: int, novel: pd.DataFrame) -> go.Figure:
    panels = ([(f"History · days 1–{start_day - 1}", history)] if history is not None else []) + [
        (f"Since Start day · days {start_day}–{end_day}", recent)
    ]
    figure = make_subplots(rows=len(panels), cols=1, shared_xaxes=True,
                           subplot_titles=[label for label, _ in panels], vertical_spacing=0.12)
    for row, (label, counts) in enumerate(panels, start=1):
        totals = counts.sum(axis=1, min_count=1)
        values = counts.div(totals.where(totals > 0), axis=0) * 100 if normalized else counts
        figure.add_trace(go.Heatmap(
            z=values.to_numpy(), x=list(range(24)), y=counts.index.tolist(),
            customdata=counts.to_numpy(), coloraxis="coloraxis", xgap=3, ygap=5,
            hovertemplate=(f"{label}<br>Entity: %{{y}}<br>Relative hour: %{{x}}"
                           "<br>Successful logons: %{customdata:,.0f}"
                           "<br>Displayed value: %{z:.1f}<extra></extra>"),
            hoverongaps=False,
        ), row=row, col=1)
    if history is not None:
        marks = novel.stack(future_stack=True).loc[lambda cells: cells].index
        if len(marks):
            figure.add_trace(go.Scatter(
                x=[hour for _, hour in marks], y=[entity for entity, _ in marks],
                mode="markers", name="No logons in history",
                marker={"symbol": "circle-open", "size": 17, "color": AMBER, "line": {"width": 2}},
                hovertemplate="%{y} · hour %{x}: active since Start day, zero in history<extra></extra>",
            ), row=len(panels), col=1)
    style_figure(figure)
    figure.update_layout(
        coloraxis={"colorscale": HEATMAP, "cmin": 0,
                   "colorbar": {"title": "%" if normalized else "Logons"}},
        plot_bgcolor=themed_text("#26364a"),
        height=max(450, len(panels) * (170 + len(recent) * 38)),
        margin={"l": 25, "r": 30, "t": 65, "b": 45},
        showlegend=history is not None and bool(novel.to_numpy().any()),
    )
    figure.update_xaxes(dtick=1)
    figure.update_xaxes(title_text="Hour within relative day (0–23)", row=len(panels), col=1)
    figure.update_yaxes(title_text=kind, autorange="reversed")
    return figure


def render() -> None:
    view_header("V2")
    now = clock.ensure()
    st.caption(f"As of {clock.moment(now)}; events after this time are excluded.")
    if now <= 0:
        st.info("No events are known at the start of day 1.")
        return
    root = data_root()
    days_available = available_days(root)
    if not days_available:
        st.error("No clean/auth/day=N Parquet partitions found. Set LANL_OUT or place data in data/.")
        return
    st.caption("Compare each entity's earlier days with activity since Start day. Counts describe logons, not an anomaly score.")
    st.warning("Authentication files may contain raw events. The project human-account and success filter is applied at query time; duplicate removal is not performed. Confirm the clean build with TV3.")
    filters, settings = st.columns([2, 1], gap="large")
    kind = filters.radio("Entity type", ["User", "Destination host"], horizontal=True, key="v2_kind")
    entity_type = "user" if kind == "User" else "host"
    try:
        options = entities(root, entity_type, now)
    except Exception as exc:
        st.error(f"Could not read the curated entity index: {exc}")
        return
    selected = filters.multiselect("Entities", options, max_selections=12, key="v2_entities_" + entity_type)
    end_day = (now - 1) // 86400 + 1
    key = "v2_start_day"
    if st.session_state.get(key, 1) > end_day:
        st.session_state[key] = end_day
    start_day = settings.number_input("Start day", min_value=1, max_value=end_day,
                                    value=2 if end_day > 1 else 1, key=key,
                                    help="Days before this form the history; this day through the clock is the current window.")
    normalized = settings.toggle("Compare hourly patterns (%)", key="v2_normalized",
                                 help="Each row is normalized within its own period; raw counts remain in hover and the table.")
    ranked = settings.checkbox("Sort by activity since Start day", value=True, key="v2_ranked")
    days = (start_day, end_day)
    st.caption("The last day ends at the clock time; counts for that day may be partial.")
    missing_history = sorted(set(range(1, start_day)) - set(days_available))
    missing_recent = sorted(set(range(start_day, end_day + 1)) - set(days_available))
    if missing_history:
        st.warning(f"History is incomplete: missing clean-auth days {missing_history}. Historical counts and new-hour status are unknown.")
    if missing_recent:
        st.warning(f"Since-Start period is incomplete: missing clean-auth days {missing_recent}. Its hourly totals are unknown.")
    if start_day == 1:
        st.info("Start day 1 has no earlier days to compare. Choose a later Start day to identify newly active hours.")
    if not selected:
        st.info("Select at least one entity to display activity.")
        return
    try:
        activity = hourly_counts(root, entity_type, selected, *days, now=now)
        history_activity = (hourly_counts(root, entity_type, selected, 1, start_day - 1,
                                          now=now) if start_day > 1 else None)
    except Exception as exc:
        st.error(f"Could not query clean authentication data: {exc}")
        return
    matrix = _matrix(activity, selected)
    if ranked:
        matrix = matrix.loc[matrix.sum(axis=1, min_count=1).sort_values(ascending=False).index]
    history = _matrix(history_activity, selected).reindex(matrix.index) if history_activity is not None else None
    novel = history.eq(0) & matrix.gt(0) if history is not None else pd.DataFrame(False, index=matrix.index, columns=matrix.columns)
    a, b, c = st.columns(3)
    a.metric("Entities compared", len(selected))
    observed = matrix.sum().sum()
    b.metric("Logons since Start day", f"{observed:,.0f}" if matrix.notna().any().any() else "Unknown")
    c.metric("Newly active entity-hours", int(novel.to_numpy().sum())
             if history is not None and not missing_history and not missing_recent else "Unknown")
    chart_tab, table_tab = st.tabs(["History comparison", "Hourly evidence"])
    with chart_tab:
        st.plotly_chart(_figure(history, matrix, normalized, kind, start_day, end_day, novel),
                        width="stretch", theme=None,
                        alt=("Earlier and since-Start logon counts by entity and hour; outlined cells were inactive in known history."
                             if history is not None else "Logon counts since Start day by entity and hour; no earlier-day history is selected."))
        if history is not None:
            st.caption("Outlined cells had logons since Start day but none in the known earlier days. Both panels use one colour scale; counts span different numbers of days.")
        if normalized:
            st.caption("Percentages use each entity's observed total within each period. Compare shape, not absolute volume; zero-total rows have no defined percentages.")
    with table_tab:
        evidence = matrix.stack(future_stack=True).rename("Since Start day").to_frame()
        if history is not None:
            evidence.insert(0, "History", history.stack(future_stack=True))
            evidence["New hour"] = novel.stack(future_stack=True).map({True: "Yes", False: ""})
            evidence.loc[evidence["History"].isna() | evidence["Since Start day"].isna(), "New hour"] = "Unknown"
        evidence.index.names = ["Entity", "Hour"]
        st.dataframe(evidence.reset_index(), width="stretch", hide_index=True,
                     alt="Hourly counts for each selected entity, comparing earlier days with days since Start day.")
    inspect, action = st.columns([3, 1], vertical_alignment="bottom")
    entity = inspect.selectbox("Continue investigation with", selected, key="v2_inspect")

    def open_profile():
        st.session_state["v4_use_ctx"] = False
        st.session_state["v4_kind"] = "User" if entity_type == "user" else "Host"
        st.session_state["v4_entity_" + entity_type] = entity
        st.session_state["v4_start_day"] = start_day
        navigate("V4")

    action.button("Inspect entity →", on_click=open_profile, key="v2_open_profile", width="stretch")
    st.caption("Gray cells: a day partition is missing or an hour has not yet occurred. A known zero means no matching logons in the supplied partitions, whose presence alone does not verify full coverage. Hours are relative to dataset start, not wall-clock time.")
