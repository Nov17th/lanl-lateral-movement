"""V4 entity profile from local clean and curated Parquet data."""

import plotly.express as px
import streamlit as st
from dashboard.ui import view_header

from dashboard import clock
from dashboard.lanl_data import available_days, data_root, entities, profile
from dashboard.style import AMBER, BLUE, style_figure
from dashboard.spread_data import raised_at, start_of
from dashboard.views.process_tab import render_for_entity


def render() -> None:
    view_header("V4")
    now = clock.ensure()
    st.caption(f"As of {clock.moment(now)}; events after this time are excluded.")
    ctx = st.session_state.get("investigation_context")
    use_context = ctx is not None and st.toggle(
        "Start from the alert selected in the alert queue", value=True, key="v4_use_ctx")
    if use_context:
        available_at = raised_at(ctx.time_seconds)
        if now < available_at:
            st.info(f"The selected alert is not available at {clock.moment(now)}. "
                    f"It is raised at {clock.moment(available_at)}, once its hour ends.")
            st.button("Set the clock to the alert", on_click=clock.set_to,
                      args=(available_at,), key="v4_goto_alert")
            return
        st.caption(f"Alert on {ctx.entity_type} **{ctx.entity_id}** · flagged hour starts at "
                   f"{clock.moment(ctx.time_seconds)} · raised at {clock.moment(available_at)}")
    if now <= 0:
        st.info("No events are known at the start of day 1.")
        return
    root = data_root()
    days_available = available_days(root)
    if not days_available:
        st.error("No clean/auth/day=N Parquet partitions found. Set LANL_OUT or place data in data/.")
        return
    st.caption("First remote visit means this user's earliest observed remote login to the destination, from any source host. It is not proof of suspicious activity; confirm the edge history covers the required period.")
    st.warning("Authentication files may contain raw events. The project human-account and success filter is applied at query time; duplicate removal is not performed. Confirm the clean build with TV3.")
    kind = ctx.entity_type.title() if use_context else st.radio(
        "Profile type", ["User", "Host"], horizontal=True, key="v4_kind")
    try:
        options = entities(root, kind.lower(), now)
    except Exception as exc:
        st.error(f"Could not read the curated entity index: {exc}")
        return
    if not options:
        st.info("No entities are available in the index.")
        return
    if use_context:
        entity = ctx.entity_id
        if entity not in options:
            st.warning("The selected alert's entity is missing from the curated index at this time. "
                       "Check that the alert and profile files cover the same period and build.")
            return
    else:
        entity = st.selectbox("Entity", options, index=None, placeholder="Choose an entity", key="v4_entity_" + kind.lower())
    end_day = (now - 1) // 86400 + 1
    # Separate each alert's window from manual browsing and previously selected alerts.
    key = (f"v4_start_{ctx.entity_type}_{ctx.entity_id}_{ctx.time_seconds}" if use_context else "v4_start_day")
    default_start = (start_of(ctx.time_seconds) - 1) // clock.DAY + 1 if use_context else 1
    if st.session_state.get(key, 1) > end_day:
        st.session_state[key] = end_day
    start_day = st.number_input("Start day", min_value=1, max_value=end_day, value=default_start, key=key)
    days = (start_day, end_day)
    st.caption("The last day ends at the clock time; the timeline may cover only part of that day.")
    missing = sorted(set(range(days[0], days[1] + 1)) - set(days_available))
    if missing:
        st.warning(f"Missing clean-auth partitions for selected days: {missing}. The timeline is incomplete.")
    st.caption("Host profiles include incoming and outgoing logons. Time is relative to dataset start, not wall-clock time.")
    if entity is None:
        st.info("Choose an entity to load its profile.")
        return
    try:
        visible, truncated = profile(root, kind.lower(), entity, *days, now=now)
    except Exception as exc:
        st.error(f"Could not query authentication and curated edge data: {exc}")
        return
    if visible.empty:
        st.info("No logon events found in the available selected partitions. This does not establish that the period was fully covered.")
        return
    if truncated:
        st.warning("Showing the most recent 5,000 events up to the clock time, in chronological order. Earlier events and first visits may be omitted; narrow the day range to inspect them.")
    if visible.loc[~visible["is_local"], "first_observed"].isna().any():
        st.warning("Some remote events have no corresponding curated edge; first-remote status is unknown. Check that the files come from the same build.")
    visible["relative_day"] = (visible["time_seconds"] - 1) // 86400 + 1
    visible["hour_in_day"] = ((visible["time_seconds"] - 1) % 86400) / 3600
    visible["visit_status"] = visible["first_observed"].map({True: "First observed remote visit", False: "Previously observed remote visit"}).fillna("Unknown remote history")
    visible.loc[visible["is_local"], "visit_status"] = "Local logon (not a remote visit)"
    a, b, c = st.columns(3)
    a.metric("Displayed logons", f"{len(visible):,}")
    b.metric("Destination hosts", visible.dest_host.nunique())
    c.metric("First remote visits", int(visible.first_observed.fillna(False).sum()))
    timeline_tab, visits_tab, process_tab = st.tabs(["Authentication timeline", "First remote visits", "Process evidence"])
    fig = px.scatter(
        visible, x="time_seconds", y="dest_host", color="visit_status", symbol="visit_status",
        color_discrete_map={"First observed remote visit": AMBER, "Previously observed remote visit": BLUE, "Local logon (not a remote visit)": "#64748b", "Unknown remote history": "#7c3aed"},
        hover_data={"user_id": True, "source_host": True, "dest_host": True, "relative_day": True, "hour_in_day": ":.2f", "time_seconds": True, "visit_status": True},
        labels={"time_seconds": "Relative time (seconds since start)", "dest_host": "Destination host", "visit_status": "Visit status"},
    )
    style_figure(fig)
    fig.update_traces(marker={"size": 12})
    with timeline_tab:
        st.plotly_chart(fig, use_container_width=True, theme=None)
    first = visible.loc[visible["first_observed"].fillna(False), ["time_seconds", "user_id", "source_host", "dest_host"]]
    if first.empty:
        st.info("No first-observed remote visits in the displayed events.")
    else:
        st.dataframe(first, hide_index=True, use_container_width=True)
    # Lazy: the process tab's queries run only while the expander is open, not at every step of the clock
    process = st.expander("Process activity", on_change="rerun")
    if process.open:
        with process:
            render_for_entity(kind.lower(), entity, start_day, end_day)
