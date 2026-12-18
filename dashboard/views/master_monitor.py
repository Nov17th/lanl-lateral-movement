"""A compact replay monitor sharing V1's reference and V3's alert semantics."""
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import clock, overview_data as data, monitor_data, tv2_data
from dashboard.live_chart import live_chart
from dashboard.style import style_figure
from dashboard.ui import metric, open_view
from dashboard.views import alert_queue, network_rhythm


@st.cache_data(ttl=60, max_entries=4, show_spinner=False)
def _network(path, modified):
    """Build the reference before cutting the visible window, like V1."""
    frame, status = data.read_table(Path(path))
    if frame is None:
        return None, status
    required = {"hour_bin", "day", "hour", "auth_logons", "auth_coverage"}
    if not required.issubset(frame.columns) or frame.hour_bin.duplicated().any():
        return None, "Hourly input schema is invalid"
    return network_rhythm.weekly_reference_data(frame.sort_values("hour_bin"), "auth_logons"), status


def network_window(frame, now, hours):
    """Keep absent hours as gaps, including a missing latest completed hour."""
    end = now // clock.HOUR
    visible = data.completed_network(frame, now, hours)
    visible = visible.set_index("hour_bin").reindex(range(max(0, end - hours), end)).rename_axis("hour_bin").reset_index()
    visible["day"] = visible.hour_bin // 24 + 1
    visible["hour"] = visible.hour_bin % 24
    return visible


def _refresh():
    _network.clear()
    alert_queue.queue.clear()
    st.session_state.pop("master_notification_cursor", None)


def _capture_alert(kind, records):
    """Capture the clicked snapshot before replay can reorder the table."""
    click = st.session_state.get(f"master_{kind}_inspect")
    if click is not None and 0 <= click["row"] < len(records):
        st.session_state["master_inspected_alert"] = (kind, records[click["row"]])
        st.session_state[clock.PLAY_KEY] = False


def _handoff(kind, row, target):
    alert_queue._open_investigation(kind, row["entity"], int(row["time_seconds"]), target)
    st.rerun(scope="app")


@st.dialog("Alert evidence", width="medium")
def _alert_details(kind, row):
    st.subheader(f"{'Account' if kind == 'user' else 'Target host'} {row['entity']}")
    st.caption(f"Raised {clock.moment(row['raised_at'])} · Replay paused for inspection")
    a, b, c = st.columns(3)
    a.metric("Hourly score", f"{row['alert_score']:.2f}")
    b.metric("Daily threshold", f"{row['threshold']:.2f}")
    ratio = row["threshold_multiple"]
    c.metric("Threshold multiple", f"{ratio:.2f}×" if pd.notna(ratio) else "Unavailable")
    st.markdown("**Reason at the alert hour**")
    st.write(row.get("reason_text", "Unavailable in this hourly export"))
    fields = {"primary_src_comp": "Source host", "top_dst_comp": "Target host", "n_new_so_far": "New hosts so far today"} if kind == "user" else {
        "n_new_users_to_host": "New users this hour", "new_user_ratio": "New user ratio", "sample_new_user": "Sample new user"}
    details = {label: str(row[key]) for key, label in fields.items() if key in row and pd.notna(row[key])}
    if details:
        st.table(details, border="horizontal", alt="Observed context at the selected alert hour")
    st.caption("Priority is a review rule based on the hourly score / daily threshold; it is not confirmation of compromise.")
    with st.container(horizontal=True):
        for target, label in (("V4", "Open profile"), ("V5", "Trace spread"), ("V6", "Explore groups")):
            st.button(label, key=f"master_detail_{target}", on_click=_handoff, args=(kind, row, target))


def _alert_panel(kind, frame, status):
    title = "Account alerts" if kind == "user" else "Target host alerts"
    with st.container(border=True, key=f"master_{kind}_panel", gap="xsmall"):
        count = "Unavailable" if frame is None else f"{len(frame):,} raised"
        st.markdown(f"**{title}** · {count}")
        if frame is None:
            with st.container(height=138, border=False):
                st.info(f"{title} unavailable. {status}")
        elif frame.empty:
            with st.container(height=138, border=False):
                st.caption("No alerts raised in this window. Thresholds need earlier days of history.")
        else:
            table = pd.DataFrame({
                "Entity": frame.entity,
                "Priority": frame.priority.map({True: "High", False: "Review"}),
                "Raised": frame.raised_at.map(lambda t: f"D{clock.day_hour(t)[0]} {clock.day_hour(t)[1]:02d}:00"),
                "Score / X": frame.threshold_multiple,
                "Inspect": "Inspect",
            })
            st.dataframe(table, hide_index=True, height=138, row_height=30,
                key=f"master_{kind}_table", width="stretch",
                alt=f"{title} within the replay window, with review priority and score relative to the daily threshold",
                column_config={
                    "Entity": st.column_config.TextColumn("Account" if kind == "user" else "Target host", width=140, pinned=True),
                    "Priority": st.column_config.TextColumn(width=65),
                    "Raised": st.column_config.TextColumn(width=90, help="Hour ending; D1 24:00 is the end of day 1."),
                    "Score / X": st.column_config.NumberColumn(format="%.2f×", width=95, help="Hourly score divided by that queue's positive daily threshold. Raw account and host scores use different scales."),
                    "Inspect": st.column_config.ButtonColumn("Evidence", key=f"master_{kind}_inspect",
                        on_click=_capture_alert, args=(kind, frame.to_dict("records")), width=80),
                })


def render(alert_loader, window_controls, settings_controls):
    now = clock.ensure()
    with window_controls:
        hours = st.segmented_control("Observation window", [24, 72, 168], default=24,
            format_func=lambda h: f"{h} h", required=True, key="master_window", persist_state="session",
            label_visibility="collapsed")
    with settings_controls:
        with st.popover("Monitor settings", icon=":material/tune:"):
            budget = st.select_slider("Budget / day / queue", [5, 10, 15, 20, 25, 50, 100],
                value=20, key="master_budget", persist_state="session")
            multiple = st.select_slider("High priority: score / threshold ≥", [1.5, 2.0, 3.0, 5.0],
                value=2.0, key="master_priority_multiple", persist_state="session")
            enabled = st.toggle("Notify on new high-priority alerts", value=True,
                key="master_notifications", persist_state="session")
            newest = st.toggle("Newest arrivals first", key="master_newest", persist_state="session")
            st.caption("Full scoring, including post-review account scores when available. Default order: high priority, then newest. V3 has separate controls.")
            st.caption("Inspect pauses replay. Scroll within either table for more alerts.")
            st.caption("Pop-ups fire on forward replay within the visible window. Initial load, rewinds and settings changes establish a silent baseline.")
            st.button("Reload inputs", icon=":material/refresh:", on_click=_refresh, key="master_reload")

    path = tv2_data.directory() / "network_hourly.parquet"
    frame, network_status = _network(str(path), path.stat().st_mtime_ns if path.is_file() else None)
    network = network_window(frame, now, hours) if frame is not None else None
    queues, statuses = alert_loader(now, hours, budget)
    queues = {kind: monitor_data.ranked_alerts(q, kind, multiple, newest) for kind, q in queues.items()}
    signature = (hours, budget, multiple, str(alert_queue._resolve_tv4_dir()), tuple(q is not None for q in queues.values()))
    cursor, arrivals = monitor_data.notification_batch(queues, now, signature,
        st.session_state.get("master_notification_cursor"), enabled)
    st.session_state["master_notification_cursor"] = cursor
    if arrivals:
        first = arrivals[0]
        st.toast(f"{len(arrivals)} new high-priority alert(s) · {first['entity']} · "
                 f"{first['threshold_multiple']:.2f}× threshold · {clock.moment(first['raised_at'])}",
                 icon=":material/notification_important:", duration="long")

    has_hours = network is not None and not network.empty
    latest = network.iloc[-1] if has_hours else None
    observed = latest.auth_logons if latest is not None else None
    reference = latest.auth_logons_median if latest is not None else None
    compared = int(network.auth_logons_upper.notna().sum()) if has_hours else 0
    elevated = int(network_rhythm.above_reference(network, "auth_logons").sum()) if has_hours else 0
    with st.container(key="master_signals"):
        a, b, c, d = st.columns(4, gap="small")
        with a:
            detail = f"Past median {reference:,.0f}" if pd.notna(reference) else "Matching weekly history not available"
            metric("Latest hour · human logons", f"{observed:,.0f}" if pd.notna(observed) else "—", detail, "blue")
        with b:
            metric("Hours above past range", str(elevated) if compared else "—",
                f"{compared} / {len(network) if has_hours else 0} hours have a reference", "amber")
        for col, kind, label in ((c, "user", "Account alerts"), (d, "host", "Target host alerts")):
            q = queues[kind]
            with col:
                priority = int(q.priority.sum()) if q is not None and not q.empty else 0
                metric(label, f"{len(q):,}" if q is not None else "—",
                    f"{priority} high priority · last {hours} h" if q is not None else "Hourly alert input unavailable", "amber" if priority else "violet")

    priority_count = sum(int(q.priority.sum()) for q in queues.values() if q is not None and not q.empty)
    missing = [label for kind, label in (("user", "account"), ("host", "host")) if queues[kind] is None]
    status = f"{priority_count} high-priority alerts · score ≥ {multiple:g}× daily threshold · Historical replay"
    if missing:
        status += f" · {' / '.join(missing)} queue unavailable"
    with st.container(key="master_status"):
        st.markdown(f":{'orange' if priority_count or missing else 'blue'}-badge[{status}]")

    left, right = st.columns([1.12, 1], gap="small")
    with left, st.container(border=True, key="master_activity_panel", gap="xsmall"):
        st.markdown("**Observed logons per hour vs recent history**")
        if has_hours:
            fig = network_rhythm.timeline(network, "auth_logons", "Logons per hour")
            fig.update_layout(title=None, height=250, margin=dict(l=15, r=75, t=8, b=55),
                legend=dict(orientation="h", x=0, y=-.22, font=dict(size=10)),
                uirevision=f"master-{hours}")
            live_chart(fig, key="master_logon_timeline", config={"displayModeBar": False})
            limited = int(network_rhythm.history_status(network, "auth_logons").eq("Limited history").sum())
            st.caption(f"{elevated} elevated hours · {limited} with limited history. Hover for evidence; drag to zoom; double-click to reset.")
        else:
            fig = go.Figure()
            style_figure(fig)
            fig.update_layout(height=250, margin=dict(l=15, r=15, t=10, b=30), xaxis_title="Relative day", yaxis_title="Logons / hour")
            fig.add_annotation(text="Start replay to reveal completed hours" if frame is not None else "Hourly observations unavailable",
                x=.5, y=.5, xref="paper", yref="paper", showarrow=False)
            st.plotly_chart(fig, theme=None, alt="No completed logon observations available at this replay time")
            st.caption(network_status if frame is None else "The first total appears at day 1, 01:00. Weekly comparisons begin from day 8.")
        st.caption("Reference: matching hour in up to four previous weeks. Missing observations remain gaps.")
        with st.container(horizontal=True, gap="small"):
            open_view("V1", "Explore activity", "master_rhythm")
            open_view("V3", "Open full alert queues", "master_full_alerts")
    with right, st.container(gap="small"):
        _alert_panel("user", queues["user"], statuses.get("user", "Input unavailable"))
        _alert_panel("host", queues["host"], statuses.get("host", "Input unavailable"))
    for kind in ("user", "host"):
        if st.session_state.get(f"master_{kind}_inspect") is not None:
            selected = st.session_state.get("master_inspected_alert")
            if selected:
                _alert_details(*selected)
                break
