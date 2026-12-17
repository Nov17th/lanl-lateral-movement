"""V2: explore clean successful authentication counts by entity and hour."""

import plotly.graph_objects as go
import streamlit as st

from dashboard import clock
from dashboard.lanl_data import available_days, data_root, entities, hourly_counts
from dashboard.style import style_figure


def render() -> None:
    st.header("V2 · Activity by entity and hour")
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
    st.markdown("**User:** SOC analyst · **Question:** Which entities are active at different hours? · **Decision:** Select an entity to investigate further.")
    st.caption("Counts describe activity, not an anomaly score. Compare with an entity's history before calling an hour unusual.")
    st.warning("Authentication files may contain raw events. The project human-account and success filter is applied at query time; duplicate removal is not performed. Confirm the clean build with TV3.")
    kind = st.radio("Entity type", ["User", "Destination host"], horizontal=True, key="v2_kind")
    entity_type = "user" if kind == "User" else "host"
    try:
        options = entities(root, entity_type, now)
    except Exception as exc:
        st.error(f"Could not read the curated entity index: {exc}")
        return
    selected = st.multiselect("Entities", options, max_selections=12, key="v2_entities_" + entity_type)
    end_day = (now - 1) // 86400 + 1
    key = "v2_start_day"
    if st.session_state.get(key, 1) > end_day:
        st.session_state[key] = end_day
    start_day = st.number_input("Start day", min_value=1, max_value=end_day, value=1, key=key)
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
    figure = go.Figure(go.Heatmap(
        z=matrix.to_numpy(), x=list(range(24)), y=matrix.index.tolist(),
        colorscale="Blues", zmin=0, colorbar={"title": "Logins"},
        hovertemplate="Entity: %{y}<br>Relative hour: %{x}<br>Successful logins: %{z}<extra></extra>",
        hoverongaps=False,
    ))
    style_figure(figure)
    figure.update_layout(
        title=f"Successful LogOn events · relative days {days[0]}–{days[1]}",
        xaxis={"title": "Hour within relative day (0–23)", "dtick": 1},
        yaxis={"title": kind, "autorange": "reversed"},
        plot_bgcolor="#cbd5e1", height=max(320, 140 + len(selected) * 45),
    )
    st.plotly_chart(figure, use_container_width=True)
    st.caption("Gray cells: a selected day partition is missing or the hour has not occurred in the selected period. Zero counts assume the supplied partitions are complete; file presence alone does not verify coverage. Hours are relative to the dataset start, not clock time.")
