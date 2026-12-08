"""Exercise an unapproved investigation handoff with invented examples."""

import streamlit as st

from dashboard.investigation import synthetic_alerts
from dashboard.profile_data import profile_events, synthetic_profile_events


def render() -> None:
    st.header("Integration rehearsal")
    st.warning("Synthetic integration test only. These are not TV4's V3 or TV1's V5, and no real alert or graph is shown.")
    st.caption("Provisional handoff: entity type, entity ID and relative event time. The team has not approved this contract.")
    alerts = synthetic_alerts()
    selected = st.selectbox("Synthetic alert", list(alerts), key="rehearsal_alert")
    if st.button("Open selected mock alert", key="rehearsal_open"):
        st.session_state["rehearsal_context"] = alerts[selected]
        st.session_state["rehearsal_step"] = "profile"

    context = st.session_state.get("rehearsal_context")
    if context is None:
        st.info("Choose a mock alert to rehearse the handoff.")
        return
    st.write(f"Selected context: **{context.entity_type} {context.entity_id}**, relative second **{context.time_seconds}**.")
    step = st.session_state.get("rehearsal_step", "profile")
    if step == "profile":
        st.subheader("Mock profile handoff")
        st.caption("This uses the V4 synthetic event fixture. It is a handoff check, not the full V4 view.")
        day = (context.time_seconds - 1) // 86400 + 1
        rows = profile_events(synthetic_profile_events(), context.entity_type, context.entity_id, day, day)
        if rows.empty:
            st.info("No profile events in the anchor day; coverage is unknown.")
        else:
            st.dataframe(rows[["time_seconds", "user_id", "source_host", "dest_host", "first_observed"]], hide_index=True, use_container_width=True)
        if st.button("Pass context to mock spread view", key="rehearsal_spread"):
            st.session_state["rehearsal_step"] = "spread"
            st.rerun()
    else:
        st.subheader("Mock spread handoff")
        st.info("No spread graph has been integrated. TV1's V5 must consume and validate the selected context.")
        if st.button("Return to mock profile", key="rehearsal_back"):
            st.session_state["rehearsal_step"] = "profile"
            st.rerun()
    if st.button("Clear mock selection", key="rehearsal_clear"):
        st.session_state.pop("rehearsal_context", None)
        st.session_state.pop("rehearsal_step", None)
        st.rerun()
