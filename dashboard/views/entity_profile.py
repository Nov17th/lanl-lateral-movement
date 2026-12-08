"""V4 synthetic entity profile, ready for later integration with curated data."""

import plotly.express as px
import streamlit as st

from dashboard.profile_data import profile_events, synthetic_profile_events
from dashboard.style import AMBER, BLUE, style_figure


def render() -> None:
    st.header("V4 · Entity profile")
    st.warning("Synthetic prototype: all logons and identifiers are invented; no LANL data is loaded.")
    st.markdown("**User:** SOC analyst · **Question:** What is this entity doing? · **Decision:** Investigate or close the alert.")
    st.caption("First observed means the first user–destination pair in the available history, not proof that the visit is suspicious.")
    events = synthetic_profile_events()
    kind = st.radio("Profile type", ["User", "Host"], horizontal=True, key="v4_kind")
    if kind == "User":
        options = sorted(events["user_id"].unique())
    else:
        options = sorted(set(events["source_host"]) | set(events["dest_host"]))
    entity = st.selectbox("Entity", options, key="v4_entity_" + kind.lower())
    days = st.slider("Relative day range", 1, 3, (1, 3), key="v4_days")
    visible = profile_events(events, kind.lower(), entity, *days)
    st.caption("Host profiles include incoming and outgoing logons. Time is relative to dataset start, not wall-clock time.")
    if visible.empty:
        st.info("No synthetic logon events for this entity in the selected days. This does not establish that the period was covered.")
        return
    visible["visit_status"] = visible["first_observed"].map({True: "First observed user–destination", False: "Previously observed user–destination"})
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
    first = visible.loc[visible["first_observed"], ["time_seconds", "user_id", "source_host", "dest_host"]]
    if first.empty:
        st.info("No first-observed user–destination pairs in this period.")
    else:
        st.dataframe(first, hide_index=True, use_container_width=True)
    with st.expander("Process activity (optional; pending TV6)"):
        st.info("The process view and its integration contract are not available yet.")
