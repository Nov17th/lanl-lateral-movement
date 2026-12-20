"""V2: explore clean successful authentication counts by entity and hour."""

import plotly.graph_objects as go
import streamlit as st
from dashboard.ui import view_header

from dashboard import clock
from dashboard.lanl_data import available_days, data_root, entities, hourly_counts
from dashboard.style import HEATMAP, style_figure
from dashboard.appearance import themed_text
from dashboard.ui import navigate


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
    st.caption("Counts describe activity, not an anomaly score. Compare with an entity's history before calling an hour unusual.")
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
    start_day = settings.number_input("Start day", min_value=1, max_value=end_day, value=1, key=key)
    normalized = settings.toggle("Compare hourly patterns (%)", key="v2_normalized",
                                 help="Normalize each entity by its observed total; unknown cells remain unknown.")
    ranked = settings.checkbox("Sort by observed activity", value=True, key="v2_ranked")
    days = (start_day, end_day)
    st.caption("The last day ends at the clock time; counts for that day may be partial.")
    missing = sorted(set(range(days[0], days[1] + 1)) - set(days_available))
    if missing:
        st.warning(f"Missing clean-auth partitions for selected days: {missing}. Totals are unknown.")
    if not selected:
        st.info("Select at least one entity to display activity.")
        return
    try:
        activity = hourly_counts(root, entity_type, selected, *days, now=now)
    except Exception as exc:
        st.error(f"Could not query clean authentication data: {exc}")
        return
    matrix = activity.pivot(index="entity", columns="hour", values="login_count").reindex(index=selected, columns=range(24))
    if ranked:
        matrix = matrix.loc[matrix.sum(axis=1, min_count=1).sort_values(ascending=False).index]
    totals = matrix.sum(axis=1, min_count=1)
    values = matrix.div(totals.where(totals > 0), axis=0) * 100 if normalized else matrix
    a, b, c = st.columns(3)
    a.metric("Entities compared", len(selected))
    observed = totals.sum(min_count=1)
    b.metric("Observed logons", f"{observed:,.0f}" if observed == observed else "Unknown")
    c.metric("Unknown entity-hour cells", int(matrix.isna().sum().sum()))
    chart_tab, table_tab = st.tabs(["Activity fingerprint", "Hourly evidence"])
    figure = go.Figure(go.Heatmap(
        z=values.to_numpy(), x=list(range(24)), y=matrix.index.tolist(), customdata=matrix.to_numpy(),
        colorscale=HEATMAP, zmin=0, xgap=3, ygap=5, colorbar={"title": "%" if normalized else "Logins"},
        hovertemplate="Entity: %{y}<br>Relative hour: %{x}<br>Successful logins: %{customdata:,.0f}<br>Displayed value: %{z:.1f}<extra></extra>",
        hoverongaps=False,
    ))
    style_figure(figure)
    figure.update_layout(
        title=f"Successful LogOn events · relative days {days[0]}–{days[1]}",
        xaxis={"title": "Hour within relative day (0–23)", "dtick": 1},
        yaxis={"title": kind, "autorange": "reversed"},
        plot_bgcolor=themed_text("#26364a"), height=max(320, 140 + len(selected) * 45),
    )
    with chart_tab:
        st.plotly_chart(figure, use_container_width=True, theme=None)
        if normalized:
            st.caption("Percentages use each entity's observed total. A zero-total entity has no defined pattern percentage; raw counts remain available in Hourly evidence.")
    with table_tab:
        st.dataframe(matrix.rename_axis("Entity"), width="stretch")
    inspect, action = st.columns([3, 1], vertical_alignment="bottom")
    entity = inspect.selectbox("Continue investigation with", selected, key="v2_inspect")

    def open_profile():
        st.session_state["v4_use_ctx"] = False
        st.session_state["v4_kind"] = "User" if entity_type == "user" else "Host"
        st.session_state["v4_entity_" + entity_type] = entity
        st.session_state["v4_start_day"] = start_day
        navigate("V4")

    action.button("Inspect entity →", on_click=open_profile, key="v2_open_profile", width="stretch")
    st.caption("Gray cells: a selected day partition is missing or the hour has not occurred in the selected period. Zero counts assume the supplied partitions are complete; file presence alone does not verify coverage. Hours are relative to the dataset start, not clock time.")
