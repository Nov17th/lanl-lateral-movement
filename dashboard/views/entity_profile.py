"""V4 entity profile from local clean and curated Parquet data."""

import plotly.express as px
import streamlit as st

from dashboard.lanl_data import available_days, data_root, entities, profile
from dashboard.style import AMBER, BLUE, style_figure


def render() -> None:
    st.header("V4 · Entity profile")
    root = data_root()
    days_available = available_days(root)
    if not days_available:
        st.error("No clean/auth/day=N Parquet partitions found. Set LANL_OUT or place data in data/.")
        return
    st.markdown("**User:** SOC analyst · **Question:** What is this entity doing? · **Decision:** Investigate or close the alert.")
    st.caption("First observed means the first user–destination pair in the supplied curated edge history, not proof that the visit is suspicious. Confirm edge history covers all 58 days.")
    st.warning("Authentication files may contain raw events. The project human-account and success filter is applied at query time; duplicate removal is not performed. Confirm the clean build with TV3.")
    kind = st.radio("Profile type", ["User", "Host"], horizontal=True, key="v4_kind")
    try:
        options = entities(root, kind.lower())
    except Exception as exc:
        st.error(f"Could not read the curated entity index: {exc}")
        return
    if not options:
        st.info("No entities are available in the index.")
        return
    entity = st.selectbox("Entity", options, index=None, placeholder="Choose an entity", key="v4_entity_" + kind.lower())
    days = st.slider("Relative day range", 1, 58, (min(days_available), min(max(days_available), 58)), key="v4_days")
    missing = sorted(set(range(days[0], days[1] + 1)) - set(days_available))
    if missing:
        st.warning(f"Missing clean-auth partitions for selected days: {missing}. The timeline is incomplete.")
    st.caption("Host profiles include incoming and outgoing logons. Time is relative to dataset start, not wall-clock time.")
    if entity is None:
        st.info("Choose an entity to load its profile.")
        return
    try:
        visible, truncated = profile(root, kind.lower(), entity, *days)
    except Exception as exc:
        st.error(f"Could not query authentication and curated edge data: {exc}")
        return
    if visible.empty:
        st.info("No logon events found in the available selected partitions. This does not establish that the period was fully covered.")
        return
    if truncated:
        st.warning("Showing the first 5,000 events in time order; narrow the day range to see a less truncated timeline.")
    if visible["first_observed"].isna().any():
        st.warning("Some events have no corresponding curated edge; first-observed status is unknown. Check that the files come from the same build.")
    visible["relative_day"] = (visible["time_seconds"] - 1) // 86400 + 1
    visible["hour_in_day"] = ((visible["time_seconds"] - 1) % 86400) / 3600
    visible["visit_status"] = visible["first_observed"].map({True: "First observed user–destination", False: "Previously observed user–destination"}).fillna("Unknown")
    st.subheader("Authentication timeline")
    fig = px.scatter(
        visible, x="time_seconds", y="dest_host", color="visit_status", symbol="visit_status",
        color_discrete_map={"First observed user–destination": AMBER, "Previously observed user–destination": BLUE},
        hover_data={"user_id": True, "source_host": True, "dest_host": True, "relative_day": True, "hour_in_day": ":.2f", "time_seconds": True, "visit_status": True},
        labels={"time_seconds": "Relative time (seconds since start)", "dest_host": "Destination host", "visit_status": "Visit status"},
    )
    style_figure(fig)
    fig.update_traces(marker={"size": 12})
    st.plotly_chart(fig, use_container_width=True)
    st.subheader("First observed visits in the selected period")
    first = visible.loc[visible["first_observed"].fillna(False), ["time_seconds", "user_id", "source_host", "dest_host"]]
    if first.empty:
        st.info("No first-observed user–destination pairs in this period.")
    else:
        st.dataframe(first, hide_index=True, use_container_width=True)
    with st.expander("Process activity (optional; pending TV6)"):
        st.info("The process view and its integration contract are not available yet.")
