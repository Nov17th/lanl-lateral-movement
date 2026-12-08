"""V2: explore synthetic successful authentication counts by entity and hour."""

import plotly.graph_objects as go
import streamlit as st

from dashboard.activity_data import aggregate_activity, synthetic_inputs
from dashboard.style import style_figure


def render() -> None:
    st.header("V2 · Activity by entity and hour")
    st.warning("Synthetic prototype: all IDs, events and coverage are invented. No LANL data is loaded.")
    st.markdown("**User:** SOC analyst · **Question:** Which entities are active at different hours? · **Decision:** Select an entity to investigate further.")
    st.caption("Counts describe activity, not an anomaly score. Compare with an entity's history before calling an hour unusual.")
    events, coverage = synthetic_inputs()
    kind = st.radio("Entity type", ["User", "Destination host"], horizontal=True, key="v2_kind")
    column = "user_id" if kind == "User" else "dest_host"
    options = sorted(events[column].dropna().unique().tolist())
    entities = st.multiselect("Entities", options, default=options, max_selections=12, key="v2_entities_" + column)
    days = st.slider("Relative day range", 1, 2, (1, 2), key="v2_days")
    if not entities:
        st.info("Select at least one entity to display activity.")
        return
    activity = aggregate_activity(events, coverage, column, entities, *days)
    matrix = activity.pivot(index="entity", columns="hour", values="login_count").reindex(index=entities, columns=range(24))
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
        plot_bgcolor="#cbd5e1", height=max(320, 140 + len(entities) * 45),
    )
    st.plotly_chart(figure, use_container_width=True)
    st.caption("Gray cells: coverage unknown or incomplete in the selected days. Pale cells on the blue scale: observed zero. Hours are relative to the dataset start, not clock time.")
