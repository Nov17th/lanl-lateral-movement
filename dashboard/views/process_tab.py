"""V4 process tab: what did this host start after people logged on, and is any of it new?

Inside V4:   render_process_tab(host=..., start_day=..., end_day=..., focus_time=None, host_options=None)
From V3:     render_from_context(st.session_state["investigation_context"])
Standalone:  render(), with its own host and day pickers. Data root: LANL_DATA (dashboard/process_data.py).
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.process_data import (CATEGORY_LABELS, SPREAD_K, WARMUP_DAYS, WINDOW_S, HostActivity,
                                    ProcessStore, data_root_from_env, missing_inputs, relative_clock,
                                    resolve_context)
from dashboard.style import AMBER, BLUE, style_figure

GRAY = "#64748b"            # de-emphasis gray (slate-500); context marks, not a series hue
INK = "#172033"             # text ink from .streamlit/config.toml
LANE = "Last logon before ▸"
MAX_ROWS = 40               # process rows drawn; the table always lists everything
X_BASE = pd.Timestamp("2000-01-01")   # day-of-year of base + (t - 1) s = LANL relative day


@st.cache_resource(show_spinner=False)
def _store(root: str) -> ProcessStore:
    return ProcessStore(root)


@st.cache_data(show_spinner=False)
def _activity(root: str, host: str, start_day: int, end_day: int) -> HostActivity:
    return _store(root).host_activity(host, start_day, end_day)


def _x(seconds: pd.Series) -> pd.Series:
    return X_BASE + pd.to_timedelta(seconds.astype("int64") - 1, unit="s")


def build_figure(a: HostActivity, focus_time: int | None = None, max_rows: int = MAX_ROWS):
    """Timeline of processes new to the host, with the last logon before each. Returns (figure, rows hidden)."""
    ns = a.new_starts
    first = ns.sort_values(["time", "proc"]).drop_duplicates("proc")
    local, other = first[first["category"] == "local"], first[first["category"] != "local"]
    keep = pd.concat([local.head(max_rows), other.head(max(0, max_rows - len(local)))]).sort_values(["time", "proc"])
    hidden = len(first) - len(keep)
    shown = ns[ns["proc"].isin(keep["proc"])]
    has_logons = shown["logon_time"].notna().any()
    rows = ([LANE] if has_logons else []) + keep["proc"].tolist()

    fig = go.Figure()
    lg = shown.dropna(subset=["logon_time"]).groupby("logon_time", as_index=False).agg(
        users=("logon_users", "first"), sources=("logon_sources", "first"),
        procs=("proc", lambda s: ", ".join(s)))
    if len(lg):
        clock = relative_clock(lg["logon_time"])
        fig.add_trace(go.Scatter(
            x=_x(lg["logon_time"]), y=[LANE] * len(lg), mode="markers", name="Last logon before a new process",
            marker={"symbol": "triangle-down", "size": 12, "color": BLUE, "line": {"color": "white", "width": 2}},
            customdata=list(zip(lg["users"], lg["sources"], clock["day"], clock["clock"], lg["procs"])),
            hovertemplate="<b>%{customdata[0]}</b> from %{customdata[1]}<br>"
                          "Day %{customdata[2]}, %{customdata[3]}<br>Followed by: %{customdata[4]}<extra></extra>"))
    for cat, name, marker in [
        ("local", CATEGORY_LABELS["local"],
         {"symbol": "circle", "size": 12, "color": AMBER, "line": {"color": "white", "width": 2}}),
        ("other", "New here, but widespread or during host warm-up",
         {"symbol": "circle-open", "size": 10, "color": GRAY, "line": {"color": GRAY, "width": 2}}),
    ]:
        d = shown[shown["category"] == "local"] if cat == "local" else shown[shown["category"] != "local"]
        if d.empty:
            continue
        why = d["category"].map(lambda c: CATEGORY_LABELS[c])
        after = d["secs_after_logon"].map(lambda v: "no logon in the 10 min before" if pd.isna(v)
                                          else f"{int(v)} s after a logon")
        fig.add_trace(go.Scatter(
            x=_x(d["time"]), y=d["proc"], mode="markers", name=name, marker=marker,
            customdata=list(zip(d["day"], d["clock"], d["accounts"], d["n_hosts_new_24h"], d["hosts_ever"],
                                why, after)),
            hovertemplate="<b>%{y}</b> · %{customdata[5]}<br>Day %{customdata[0]}, %{customdata[1]} · "
                          "%{customdata[6]}<br>Account: %{customdata[2]}<br>New on %{customdata[3]:,} hosts in "
                          "the 24 h before · ran on %{customdata[4]:,} hosts in 58 days<extra></extra>"))
    if focus_time is not None and (a.start_day - 1) * 86400 < focus_time <= a.end_day * 86400:
        fig.add_vline(x=_x(pd.Series([focus_time]))[0], line_width=1, line_color=INK,
                      annotation_text="Selected alert", annotation_position="top")
    style_figure(fig)
    fig.update_layout(
        height=150 + 26 * len(rows), showlegend=True,
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0, "title": None},
        margin={"l": 20, "r": 20, "t": 40, "b": 20})
    # always show the whole selected period, so a burst of events keeps its context
    period = _x(pd.Series([(a.start_day - 1) * 86400 + 1, a.end_day * 86400]))
    fig.update_xaxes(title="Relative day and time since the start of the data (not wall-clock time)",
                     range=[period.iloc[0], period.iloc[1]],
                     tickformatstops=[{"dtickrange": [None, 60_000], "value": "Day %-j<br>%H:%M:%S"},
                                      {"dtickrange": [60_000, None], "value": "Day %-j<br>%H:%M"}],
                     showgrid=True, gridcolor="#e2e8f0", gridwidth=1, zeroline=False)
    fig.update_yaxes(title=None, type="category", categoryorder="array", categoryarray=rows,
                     autorange="reversed", showgrid=True, gridcolor="#f1f5f9", gridwidth=1)
    return fig, hidden


def _table(a: HostActivity) -> pd.DataFrame:
    ns = a.new_starts
    link = ns["logon_users"].fillna("") + ns["logon_sources"].map(lambda s: f" from {s}" if isinstance(s, str) else "")
    return pd.DataFrame({
        "Day": ns["day"], "Time": ns["clock"], "Process": ns["proc"],
        "Type": ns["category"].map(CATEGORY_LABELS), "Account": ns["accounts"],
        "Hosts where new in 24 h before": ns["n_hosts_new_24h"], "Hosts that ever ran it": ns["hosts_ever"],
        "Last logon in the 10 min before": link.where(link != "", "none"),
        "Seconds after that logon": ns["secs_after_logon"],
        "Logons in the 10 min before": ns["n_logons_before"],
    })


def render_process_tab(host: str | None, start_day: int, end_day: int, focus_time: int | None = None,
                       host_options: list[str] | None = None, key: str = "v4proc") -> None:
    root = data_root_from_env()
    if root is None:
        st.info("Process data is not connected: set LANL_DATA to the folder that holds clean/proc and curated/tv6.")
        return
    missing = missing_inputs(root)
    if missing:
        st.warning(f"Process data is incomplete under LANL_DATA: missing {', '.join(missing)}.")
        return
    store = _store(str(root))
    if host is None:
        options = host_options if host_options else store.hosts()
        if not options:
            st.info("No destination hosts to show for this selection.")
            return
        host = st.selectbox("Host", options, key=f"{key}_host")

    st.markdown("**User:** SOC analyst · **Question:** What did this host start after people logged on, and is "
                "any of it new to the host? · **Decision:** Isolate the host and check the account, or close.")
    a = _activity(str(root), host, int(start_day), int(end_day))
    if not a.days_with_proc:
        st.info(f"No process data for {host} on days {start_day}–{end_day}. This means unknown, not quiet: "
                "process logs cover 11,959 hosts and not every day.")
        return
    gaps = sorted(set(range(start_day, end_day + 1)) - set(a.days_with_proc))
    if gaps:
        st.caption(f"No process data on day(s) {', '.join(map(str, gaps))}: those days are unknown, not quiet.")

    n_local = int((a.new_starts["category"] == "local").sum())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Process starts", f"{a.n_starts:,}", help=f"{a.n_procs:,} different processes")
    c2.metric(CATEGORY_LABELS["local"], f"{n_local:,}",
              help=f"First start ever on this host, host past its {WARMUP_DAYS}-day warm-up, and new on fewer "
                   f"than {SPREAD_K} hosts in the 24 h before")
    c3.metric("New here, widespread or warm-up", f"{len(a.new_starts) - n_local:,}")
    c4.metric("Logons followed by a new process", f"{len(a.logons_new):,}",
              help=f"of {a.n_logons_in:,} remote logons into this host; new process within {WINDOW_S // 60} min")

    if a.new_starts.empty:
        st.info("No process started here for the first time in this period.")
    else:
        fig, hidden = build_figure(a, focus_time)
        span = f"day {start_day}" if start_day == end_day else f"days {start_day}–{end_day}"
        st.markdown(f"**Processes started for the first time on {host}, {span}**, with the last remote logon "
                    f"in the {WINDOW_S // 60} minutes before each")
        st.plotly_chart(fig, width="stretch", key=f"{key}_chart")
        if hidden:
            st.caption(f"{hidden} more widespread or warm-up processes are not drawn; the table lists all.")
        busy = a.new_starts["n_logons_before"].median()
        if busy > 20:
            st.caption(f"This host receives many logons (median {busy:,.0f} in the 10 min before a new process), "
                       "so a new process cannot be tied to one logon.")
        st.markdown("**Table view: every process started for the first time here in this period**")
        st.dataframe(_table(a), hide_index=True, width="stretch")
    st.caption(
        "Process names are anonymised (P + number), so judge them by how new and how widespread they are. "
        f"*New here* = first start ever of that process on this host; during a host's first {WARMUP_DAYS} days of "
        f"process data almost everything is new. *Widespread* = new on {SPREAD_K}+ hosts in the 24 h before, "
        "usually a software rollout; the attacker's own tools also spread, so this cut-off is only a display default. "
        "Logons are remote logons by human accounts from the clean auth layer. "
        "Times are relative to the start of the data, not wall-clock time.")


@st.cache_data(show_spinner=False)
def _resolve(root: str, entity_type: str, entity_id: str, time_seconds: int):
    return resolve_context(_store(root), entity_type, entity_id, time_seconds)


def render_from_context(ctx, key: str = "v4proc_ctx") -> None:
    """From a V3 alert. ctx is the InvestigationContext (entity_type 'user' | 'host', entity_id, time_seconds)
    set by the alert queue. Shows the alert's day with the alert time marked."""
    root = data_root_from_env()
    if root is None or missing_inputs(root):
        render_process_tab(None, 1, 1, key=key)
        return
    host, options, day = _resolve(str(root), ctx.entity_type, ctx.entity_id, int(ctx.time_seconds))
    hour = (int(ctx.time_seconds) - 1) % 86400 // 3600
    if ctx.entity_type == "user":
        if host is None:
            st.info(f"{ctx.entity_id} made no remote logon in hour {hour} of day {day}, so there is no "
                    "destination host to show.")
            return
        st.caption(f"Alert on account {ctx.entity_id}, day {day}, hour {hour}: it logged on to {len(options)} "
                   f"host{'s' if len(options) != 1 else ''} that hour. The list starts with the host where most of "
                   "its logons were followed by a new process.")
    render_process_tab(host if len(options) == 1 else None, day, day, focus_time=int(ctx.time_seconds),
                       host_options=options, key=key)


def render() -> None:
    """Standalone preview of the process tab, until it is wired into V4."""
    st.header("V4 · Process tab (preview)")
    root = data_root_from_env()
    if root is None or missing_inputs(root):
        render_process_tab(None, 1, 1)
        return
    store = _store(str(root))
    hosts = store.hosts()
    lo, hi = store.day_range()
    host = st.selectbox("Host", hosts, index=hosts.index("C1215") if "C1215" in hosts else 0, key="v4proc_prev_host")
    days = st.slider("Relative day range", lo, hi, (9, 9), key="v4proc_prev_days")
    render_process_tab(host, days[0], days[1], key="v4proc_prev")
