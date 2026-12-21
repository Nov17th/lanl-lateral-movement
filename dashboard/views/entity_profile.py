"""V4 entity profile from local clean and curated Parquet data."""

import plotly.express as px
import streamlit as st

from dashboard import clock
from dashboard.lanl_data import available_days, data_root, entities, host_remote_context, profile
from dashboard.style import AMBER, BLUE, style_figure
from dashboard.spread_data import raised_at, start_of
from dashboard.views.process_tab import render_for_entity
from dashboard.process_data import relative_clock

V2_MAX = 12  # V2 compares at most 12 entities


def compare_in_v2(accounts: list[str], start_day: int) -> None:
    """Open V2 on these accounts (the ones seen in a logon by now), from start_day: a callback, so V2 is drawn with
    them."""
    known = set(entities(data_root(), "user", clock.now()))
    st.session_state["v2_kind"] = "User"
    st.session_state["v2_entities_user"] = [a for a in accounts if a in known][:V2_MAX]
    st.session_state["v2_start_day"] = start_day
    st.session_state["dashboard_view"] = "V2"


def v2_start_day(first_outbound, end_day: int) -> int:
    """V2's Start day for a host's accounts: the day the first of them left the host, so the days before are their
    history; at least day 2, which has a day before it."""
    first = (int(min(first_outbound)) - 1) // clock.DAY + 1 if len(first_outbound) else end_day
    return max(2, min(first, end_day)) if end_day > 1 else 1


def render() -> None:
    if not clock.in_shell():
        st.header("V4 · Entity profile")
    now = clock.ensure()
    if not clock.in_shell():   # in the dashboard the bar shows the moment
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
    if kind.lower() == "host":
        try:
            remote, accounts, missing_context = host_remote_context(root, entity, now)
        except Exception as exc:
            st.error(f"Could not query remote host context: {exc}")
            return
        st.subheader("Remote access at this host")
        st.caption(f"Observed successful remote logons from day 1 through {clock.moment(now)}; independent of the timeline Start day.")
        incoming, outgoing = st.columns(2, gap="medium")
        with incoming.container(border=True):
            st.metric("Into this host", f"{remote['incoming']:,} logons")
            st.caption(f"From {remote['source_hosts']:,} source hosts")
        with outgoing.container(border=True):
            st.metric("Out of this host", f"{remote['outgoing']:,} logons")
            st.caption(f"To {remote['destination_hosts']:,} destination hosts")
        st.caption(f"Outbound authentication: {remote['outbound_ntlm']:,} of {remote['outgoing']:,} observed remote logons used NTLM. Authentication type is context, not a score.")
        if missing_context:
            st.warning(f"Remote host context is incomplete: missing clean-auth days {missing_context}. Counts are observed lower bounds; familiar sources may be unknown.")
        st.markdown(f"**Accounts used for outgoing remote logons ({len(accounts)})**")
        if accounts.empty:
            st.caption("No outgoing remote logons are observed by this clock time.")
        else:
            display = accounts.rename(columns={
                "user_id": "Account", "first_outbound": "First observed outbound",
                "outbound_logons": "Outbound logons", "familiar_source": "Familiar source before today",
                "prior_source_logons": "Logons from familiar source",
            }).copy()
            display["First observed outbound"] = display["First observed outbound"].map(clock.moment)
            st.dataframe(display, hide_index=True, width="stretch",
                         alt="Accounts used for remote logons from this host, their first observed departure and most frequent earlier source host.")
            top = accounts.sort_values("outbound_logons", ascending=False).head(V2_MAX)
            start = v2_start_day(top["first_outbound"], (now - 1) // clock.DAY + 1)
            more = f" (the {V2_MAX} with most logons)" if len(accounts) > V2_MAX else ""
            st.button(f"Compare these accounts' hours in V2{more}", key="v4_to_v2", icon=":material/arrow_forward:",
                      on_click=compare_in_v2, args=(list(top["user_id"].astype(str)), start),
                      help=f"V2 opens on these accounts with Start day {start}, the day the first of them left this "
                           "host: the days before are their history.")
        st.caption("Familiar source is the most frequent source of successful remote logons on complete days before today's relative day; tied sources are listed together. A sole familiar source is only the sole observed source, not a trusted machine.")
    if visible.empty:
        st.info("No logon events found in the available selected partitions. This does not establish that the period was fully covered.")
        return
    if truncated:
        st.warning("Showing the most recent 5,000 events up to the clock time, in chronological order. Earlier events and first visits may be omitted; narrow the day range to inspect them.")
    if visible.loc[~visible["is_local"], "first_observed"].isna().any():
        st.warning("Some remote events have no corresponding curated edge; first-remote status is unknown. Check that the files come from the same build.")
    visible["relative_day"] = (visible["time_seconds"] - 1) // 86400 + 1
    visible["hour_in_day"] = ((visible["time_seconds"] - 1) % 86400) / 3600
    visible["relative_time"] = visible["time_seconds"].map(clock.moment)
    visible["visit_status"] = visible["first_observed"].map({True: "First observed remote visit", False: "Previously observed remote visit"}).fillna("Unknown remote history")
    visible.loc[visible["is_local"], "visit_status"] = "Local logon (not a remote visit)"
    if kind.lower() == "host":
        visible["direction"] = "Local"
        visible.loc[~visible["is_local"] & visible["source_host"].eq(entity), "direction"] = "Outgoing"
        visible.loc[~visible["is_local"] & visible["dest_host"].eq(entity), "direction"] = "Incoming"
    else:
        visible["direction"] = "Outgoing"
    a, b, c = st.columns(3)
    a.metric("Displayed logons", f"{len(visible):,}")
    b.metric("Destination hosts", visible.dest_host.nunique())
    c.metric("First remote visits", int(visible.first_observed.fillna(False).sum()))
    timeline_tab, visits_tab = st.tabs(["Authentication timeline", "First remote visits"])
    with timeline_tab:
        timeline = visible
        if kind.lower() == "host":
            direction = st.segmented_control("Timeline direction", ["All", "Incoming", "Outgoing", "Local"],
                                             default="All", required=True, key="v4_timeline_direction")
            if direction != "All":
                timeline = visible.loc[visible["direction"].eq(direction)]
        if timeline.empty:
            st.info("No displayed logons match this direction in the selected timeline days.")
        else:
            fig = px.scatter(
                timeline, x="time_seconds", y="dest_host", color="visit_status", symbol="visit_status",
                color_discrete_map={"First observed remote visit": AMBER, "Previously observed remote visit": BLUE, "Local logon (not a remote visit)": "#64748b", "Unknown remote history": "#7c3aed"},
                hover_data={"user_id": True, "source_host": True, "dest_host": True, "direction": True,
                            "auth_type": True, "relative_time": True, "time_seconds": True, "visit_status": True},
                labels={"time_seconds": "Relative time (seconds since start)", "dest_host": "Destination host",
                        "visit_status": "Visit status", "auth_type": "Authentication type",
                        "relative_time": "Relative time", "direction": "Direction"},
            )
            style_figure(fig)
            fig.update_traces(marker={"size": 12})
            st.plotly_chart(fig, width="stretch", theme=None,
                            alt="Authentication events up to the shared clock, with remote direction and authentication type in hover details.")
    with visits_tab:
        first = visible.loc[visible["first_observed"].fillna(False),
                            ["time_seconds", "user_id", "source_host", "dest_host", "auth_type"]]
        if first.empty:
            st.info("No first-observed remote visits in the displayed events.")
        else:
            first = first.copy()
            event_time = relative_clock(first.pop("time_seconds"))
            first.insert(0, "Time (relative)", "Day " + event_time["day"].astype(str) + " " + event_time["clock"])
            st.dataframe(first, hide_index=True, width="stretch",
                         alt="First observed remote visits in the displayed authentication events, including authentication type.")
    # Lazy: the process tab's queries run only while the expander is open, not at every step of the clock
    process = st.expander("Process activity", on_change="rerun")
    if process.open:
        with process:
            render_for_entity(kind.lower(), entity, start_day, end_day)
