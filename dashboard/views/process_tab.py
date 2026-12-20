"""V4 process tab: what did this host start after people logged on, and is any of it new?

Shows only what is known at the dashboard's clock (dashboard/clock.py), like the other investigation views. The tab
reads top-down: a title that states the finding (which logon was followed by processes never run on the
host before) and a subtitle with the keys written into it, the timeline (zoomed to the new processes by default), then
the table and the definitions in tabs (V4 may show the tab inside an expander, where expanders cannot nest).
Inside V4:   render_for_entity(entity_type, entity_id, start_day, end_day): V4's entity ('host' or 'user', as in
             InvestigationContext) over the days V4 shows, cut at the clock
From V3:     render_from_context(st.session_state["investigation_context"]): from LOOK_BACK_H before the alert
             (where V5's and V6's spread starts) to the clock, "Live" or "When the alert was raised"
Standalone:  render(), a preview with V4's choices. Data: the team's data folder (process_data.tv6_root).
With the closed-loop SOC replay (docs/soc-loop.md, read from LANL_OUT as V5 reads it), the logons its cut-offs blocked
are left out, as in V5 and V6, and a line under the title names the host's or account's cut-offs in the period, which
a bar along the top of the timeline also marks.
Besides new processes, the tab shows accounts new here: a human account that ran its first program on the host within
10 min after its own remote logon into it (process_data.ProcessStore.account_firsts), the step right after an attacker
gets in. Opened for an account, the caption names the hosts the account was new to.
"""
from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis.spread import LOOK_BACK_H
from dashboard import clock as sim_clock
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.clock import moment
from dashboard.page_text import CUT_COLOR, LOCK, MUTED, heading, mark, n_of, soc_line
from dashboard.process_data import (ACCOUNT_COLUMNS, ACCOUNT_LABELS, BUSY_LOGONS, CATEGORY_LABELS, DAY, OPTIONAL,
                                    SPREAD_K, WARMUP_DAYS, WINDOW_S, HostActivity, ProcessStore, at, cut_offs, day_of,
                                    missing_inputs, relative_clock, resolve_context, tv6_root)
from dashboard.spread_data import raised_at, start_of
from dashboard.lanl_data import data_root
from dashboard.style import AMBER, BLUE, style_figure

GRAY = "#64748b"            # de-emphasis gray (slate-500); context marks, not a series hue
BAND = "#18283e"            # the flagged hour, behind the marks (V5's band colour)
LANE = "Last logon before ▸"
ACCOUNT_LANE = "Account new here ▸"
# Accounts new here: teal-600, a hue the tab's blue (logons) and amber (rare processes) do not use. It passes the
# dataviz skill's palette check (scripts/validate_palette.js) next to both, also for colour-blind readers (worst ΔE
# 13.6, amber, deutan); style.TEAL (#0f766e) fails its chroma floor (reads gray, like the warm-up marks).
ACCOUNT_COLOR = "#0d9488"
MAX_ROWS = 40               # process rows drawn; the table always lists everything
X_BASE = pd.Timestamp("2000-01-01")   # day-of-year of base + (t - 1) s = LANL relative day
LIVE, AT_ALERT = "Live", "When the alert was raised"   # the same choice as V5 and V6
AROUND, WHOLE = "Around the rare new processes and accounts", "Whole period"


@st.cache_resource(show_spinner=False)
def _store(root: str) -> ProcessStore:
    return ProcessStore(root)


def _soc() -> tuple[str | None, tuple | None]:
    """(LANL_OUT, the session's SOC replay as a cache key, soc_replay.session_key); the key is None before the
    replay's inputs exist."""
    out = data_root()
    if out is None or sr.missing_inputs(out):
        return None, None
    return str(out), sr.session_key(st.session_state)


def _run(out: str | None, soc_key) -> soc.SocRun | None:
    return None if soc_key is None else sr.run_for(out, soc_key)


@st.cache_data(show_spinner=False, max_entries=64)
def _activity(root: str, host: str, t_lo: int, t_hi: int, now: int, out: str | None = None,
              soc_key=None) -> HostActivity:
    return _store(root).host_activity(host, t_lo, t_hi, now, run=_run(out, soc_key))


@st.cache_data(show_spinner=False, max_entries=64)
def _account_hosts(root: str, user: str, t_lo: int, t_hi: int, out: str | None = None, soc_key=None) -> pd.DataFrame:
    return _store(root).user_destinations(user, t_lo, t_hi, run=_run(out, soc_key))


@st.cache_data(show_spinner=False, max_entries=64)
def _account_firsts_of(root: str, user: str, t_lo: int, t_hi: int, out: str | None = None,
                       soc_key=None) -> pd.DataFrame | None:
    return _store(root).account_firsts(user, t_lo, t_hi, run=_run(out, soc_key))


def _accounts(a: HostActivity) -> pd.DataFrame:
    """The accounts new to the host in the period, oldest first; empty when account_first_run is not built."""
    return pd.DataFrame(columns=ACCOUNT_COLUMNS) if a.account_firsts is None else a.account_firsts


def _and(items: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _x(seconds: pd.Series) -> pd.Series:
    return X_BASE + pd.to_timedelta(seconds.astype("int64") - 1, unit="s")


def finding(a: HostActivity) -> tuple[str, str]:
    """The title (the logon followed by the most processes new to the host and not widespread, or what else was
    found) and the subtitle (the keys of the marks, written into the words, and how many logons were followed by a
    new process)."""
    ns, host, acc = a.new_starts, a.host, _accounts(a)
    span = f"from {at(a.t_lo)} to {moment(a.t_hi)}"
    live = acc[acc["category"] == "account"]
    local = ns[ns["category"] == "local"]
    linked = local.dropna(subset=["logon_time"])
    other = len(ns) - len(local)
    same = live.iloc[:0]   # accounts new here after the logon the title names
    if ns.empty:
        title = f"Nothing new started on {host} {span}"
    elif len(linked):
        g = (linked.groupby(["logon_time", "logon_users", "logon_sources"], as_index=False)
             .agg(n=("proc", "size"), last=("time", "max"))
             .sort_values(["n", "logon_time"], ascending=[False, True]).iloc[0])
        minutes = max(1, math.ceil((int(g["last"]) - int(g["logon_time"])) / 60))
        title = (f"{n_of(int(g['n']), 'process', 'processes')} never run on {host} before started within "
                 f"{minutes} min after {g['logon_users']} logged on from {g['logon_sources']} "
                 f"({at(int(g['logon_time']))})")
        same = live[live["logon_time"] == int(g["logon_time"])]
        if len(same):
            title += f", and {_and(same['account'].tolist())} had never run a program on {host} before"
        if len(local) > g["n"]:
            title += f"; {len(local) - int(g['n'])} more at other times"
    elif len(local):
        title = (f"{n_of(len(local), 'process', 'processes')} never run on {host} before started {span}, none "
                 f"within {WINDOW_S // 60} min after a remote logon")
    else:
        title = (f"No rare new process on {host} {span}: {n_of(other, 'process', 'processes')} new here, all "
                 "widespread or in the host's first days of process data")
    live = live.drop(same.index)
    if len(live):   # an account new here after warm-up: said first, unless a logon was followed by rare processes
        r = live.iloc[0]
        said = (f"{r['account']} ran its first program on {host} within "
                f"{max(1, math.ceil(int(r['secs_after_logon']) / 60))} min after it logged on from "
                f"{r['logon_sources']} ({at(int(r['logon_time']))})")
        if len(live) > 1:
            said += f", and {n_of(len(live) - 1, 'more account')} the same way"
        if len(linked):
            title = f"{title}; {said}"
        else:
            rest = f"no process new to {host} started {span}" if ns.empty else title[0].lower() + title[1:]
            title = f"{said}; {rest}"
    keys = []
    if len(ns):
        keys.append(f"{mark(AMBER)} new here and rare: {len(local)}")
        keys.append(f"{mark(GRAY, '○')} new here but widespread or in warm-up: {other}")
    if len(acc):
        n_live = int((acc["category"] == "account").sum())
        keys.append(f"{mark(ACCOUNT_COLOR, '◆')} account new here (its first program, within {WINDOW_S // 60} min "
                    f"after its own logon): {n_live}")
        if len(acc) > n_live:
            keys.append(f"{mark(GRAY, '◇')} the same during host warm-up: {len(acc) - n_live}")
    if ns["logon_time"].notna().any() or len(acc):
        keys.append(f"{mark(BLUE, '▼')} the last remote logon before each")
    done = (f"{len(a.logons_new):,} of the {n_of(a.n_logons_done, 'remote logon')} into {host} "
            f"{'was' if len(a.logons_new) == 1 else 'were'} followed by a new process within {WINDOW_S // 60} min")
    if ns.empty:
        done = f"{a.n_starts:,} process starts, all of processes the host had run before; " + done
    return title, " · ".join(keys + [done]) + "."


def focus_range(a: HostActivity, min_pad: int = 120, share: float = 0.6) -> tuple[int, int] | None:
    """Where to zoom: from the first rare new process (category local) or account new here after warm-up, or the
    logon before it, to the last, with some room. Warm-up and widespread rows do not count: a host's warm-up fills its
    first days of process data, so they would stretch the zoom over the whole period. None when there is nothing rare
    or it already spans most of the period."""
    ns = a.new_starts[a.new_starts["category"] == "local"]
    acc = _accounts(a)
    acc = acc[acc["category"] == "account"]
    if ns.empty and acc.empty:
        return None
    times = pd.concat([s for s in (ns["time"], ns["logon_time"].dropna(), acc["time"], acc["logon_time"])
                       if len(s)]).astype("int64")
    lo, hi = int(times.min()), int(times.max())
    pad = max(min_pad, (hi - lo) // 10)
    lo, hi = max(a.t_lo, lo - pad), min(a.t_hi, hi + pad)
    return None if hi - lo >= share * (a.t_hi - a.t_lo) else (lo, hi)


def build_figure(a: HostActivity, focus_time: int | None = None, max_rows: int = MAX_ROWS,
                 x_range: tuple[int, int] | None = None, cuts: pd.DataFrame | None = None):
    """Timeline of processes new to the host, with the last logon before each and the flagged hour as a band: the
    accounts new here in a lane under the logons, each named, then the rare new processes (category local), each
    group in order of time, then the widespread and warm-up ones, which a host's first days of process data fill. The
    keys are in the subtitle (finding), so the chart has no legend. x_range: a zoom (focus_range); only the processes
    and accounts in it get a row or a mark, the processes left out are counted as hidden. cuts: the SOC's cut-offs of
    the host or account in the period (process_data.cut_offs), each a bar along the top while it held, named where it
    begins, with a dotted line there, in the ink V5 draws its cut-offs in. Returns (figure, process rows hidden)."""
    ns = a.new_starts
    first = ns.sort_values(["time", "proc"]).drop_duplicates("proc")
    n_procs = len(first)
    if x_range:   # a row with no mark in the zoom would stay empty
        first = first[first["time"].between(*x_range)]
    local, other = first[first["category"] == "local"], first[first["category"] != "local"]
    keep = pd.concat([local.head(max_rows), other.head(max(0, max_rows - len(local)))])   # local first, each by time
    hidden = n_procs - len(keep)
    shown = ns[ns["proc"].isin(keep["proc"])]
    acc = _accounts(a)
    if x_range:
        acc = acc[acc["time"].between(*x_range)]
    has_logons = shown["logon_time"].notna().any() or len(acc)
    rows = ([LANE] if has_logons else []) + ([ACCOUNT_LANE] if len(acc) else []) + keep["proc"].tolist()
    lo, hi = x_range if x_range else (a.t_lo, a.t_hi)

    fig = go.Figure()
    cols = ["logon_time", "logon_users", "logon_sources", "what"]   # each logon and what followed it
    followed = [shown.dropna(subset=["logon_time"]).assign(what=lambda d: d["proc"])[cols],
                acc.assign(logon_users=acc["account"], what="first program of " + acc["account"] + " here")[cols]]
    lg = pd.concat([f for f in followed if len(f)]) if any(len(f) for f in followed) else pd.DataFrame(columns=cols)
    lg = lg.groupby("logon_time", as_index=False).agg(   # several accounts in one second: the processes' row has all
        users=("logon_users", "first"), sources=("logon_sources", "first"), procs=("what", lambda s: ", ".join(s)))
    if len(lg):
        clock = relative_clock(lg["logon_time"])
        fig.add_trace(go.Scatter(
            x=_x(lg["logon_time"]), y=[LANE] * len(lg), mode="markers", name="Last logon before a new process",
            marker={"symbol": "triangle-down", "size": 13, "color": BLUE, "line": {"color": "white", "width": 2}},
            customdata=list(zip(lg["users"], lg["sources"], clock["day"], clock["clock"], lg["procs"])),
            hovertemplate="<b>%{customdata[0]}</b> from %{customdata[1]}<br>"
                          "Day %{customdata[2]}, %{customdata[3]}<br>Followed by: %{customdata[4]}<extra></extra>"))
    right = lo + 0.8 * (hi - lo)   # a name near the right end goes to the left of its mark
    for cat, marker in [
        ("account", {"symbol": "diamond", "size": 14, "color": ACCOUNT_COLOR, "line": {"color": "white", "width": 2}}),
        ("warmup", {"symbol": "diamond-open", "size": 12, "color": GRAY, "line": {"color": GRAY, "width": 2}}),
    ]:
        d = acc[acc["category"] == cat]
        if d.empty:
            continue
        fig.add_trace(go.Scatter(
            x=_x(d["time"]), y=[ACCOUNT_LANE] * len(d), mode="markers+text", name=ACCOUNT_LABELS[cat], marker=marker,
            text=d["account"], textfont={"size": 11, "color": MUTED},
            textposition=["middle left" if t > right else "middle right" for t in d["time"]],
            cliponaxis=x_range is not None,
            customdata=list(zip(d["day"], d["clock"], d["secs_after_logon"], d["logon_sources"],
                                d["procs"].fillna("not recorded"), [ACCOUNT_LABELS[cat]] * len(d))),
            hovertemplate="<b>%{text}</b> · %{customdata[5]}<br>Day %{customdata[0]}, %{customdata[1]} · its first "
                          "program here, %{customdata[2]} s after it logged on from %{customdata[3]}<br>"
                          "Program: %{customdata[4]}<extra></extra>"))
    for cat, name, marker in [
        ("local", CATEGORY_LABELS["local"],
         {"symbol": "circle", "size": 13, "color": AMBER, "line": {"color": "white", "width": 2}}),
        ("other", "New here, but widespread or during host warm-up",
         {"symbol": "circle-open", "size": 11, "color": GRAY, "line": {"color": GRAY, "width": 2}}),
    ]:
        d = shown[shown["category"] == "local"] if cat == "local" else shown[shown["category"] != "local"]
        if d.empty:
            continue
        why = d["category"].map(lambda c: CATEGORY_LABELS[c])
        after = d["secs_after_logon"].map(lambda v: "no logon in the 10 min before" if pd.isna(v)
                                          else f"{int(v)} s after a logon")
        fig.add_trace(go.Scatter(
            x=_x(d["time"]), y=d["proc"], mode="markers", name=name, marker=marker,
            cliponaxis=x_range is not None,   # whole period: every mark is in it, so one at an end is drawn whole
            customdata=list(zip(d["day"], d["clock"], d["accounts"], d["n_hosts_new_24h"], d["hosts_by_now"],
                                why, after)),
            hovertemplate="<b>%{y}</b> · %{customdata[5]}<br>Day %{customdata[0]}, %{customdata[1]} · "
                          "%{customdata[6]}<br>Account: %{customdata[2]}<br>New on %{customdata[3]:,} hosts in "
                          "the 24 h before · run on %{customdata[4]:,} hosts up to now<extra></extra>"))
    if focus_time is not None:   # the hour the alert flags, as a band behind the marks (enclosure groups what is in it)
        b0, b1 = max(int(focus_time), lo), min(int(focus_time) + 3599, hi)
        if b0 == lo and b1 == hi:   # a band over the whole chart says nothing: name the hour instead
            hour = f"{at(int(focus_time))}–{at(int(focus_time) + 3600)[-5:]}"
            fig.add_annotation(text=f"All in the flagged hour ({hour})",
                               xref="paper", yref="paper", x=0, y=1, xanchor="left", yanchor="bottom", yshift=4,
                               showarrow=False, font={"size": 11, "color": MUTED})
        elif b0 <= b1:
            band = _x(pd.Series([b0, b1]))
            fig.add_vrect(x0=band.iloc[0], x1=band.iloc[1], fillcolor=BAND, line_width=0, layer="below",
                          annotation_text="Flagged hour", annotation_position="top left",
                          annotation_font={"size": 11, "color": MUTED})
    for c in cuts.itertuples(index=False) if cuts is not None else ():
        c0, c1 = max(int(c.start_at), lo), min(int(c.end_at), hi)
        if c0 > c1:
            continue
        x0, x1 = _x(pd.Series([c0, c1]))
        fig.add_shape(type="line", xref="x", yref="paper", x0=x0, x1=x1, y0=1, y1=1,
                      line={"color": CUT_COLOR, "width": 4})
        if int(c.start_at) >= lo:
            fig.add_shape(type="line", xref="x", yref="paper", x0=x0, x1=x0, y0=0, y1=1,
                          line={"color": CUT_COLOR, "width": 1.5, "dash": "dot"})
        fig.add_annotation(text=f"{LOCK} {c.target} {'isolated' if c.kind == soc.ISOLATE_HOST else 'reset'}",
                           xref="x", yref="paper", x=x0, y=1, xanchor="left", yanchor="bottom", yshift=3,
                           showarrow=False, font={"size": 11, "color": CUT_COLOR})
    style_figure(fig)
    fig.update_layout(height=110 + 28 * len(rows), showlegend=False, margin={"l": 20, "r": 20, "t": 28, "b": 20})
    period = _x(pd.Series([lo, hi]))
    if day_of(lo) == day_of(hi):   # one day: the day goes in the axis title, the ticks show only the time
        fig.update_xaxes(title={"text": f"Time on day {day_of(lo)} (relative day of the LANL data, not a calendar "
                                        "date)", "font": {"size": 12, "color": MUTED}},
                         tickformat="%H:%M" if hi - lo >= 300 else "%H:%M:%S")
    else:
        fig.update_xaxes(title={"text": "Time (relative day of the LANL data, not a calendar date)",
                                "font": {"size": 12, "color": MUTED}},
                         tickformatstops=[{"dtickrange": [None, 60_000], "value": "Day %-j<br>%H:%M:%S"},
                                          {"dtickrange": [60_000, None], "value": "Day %-j<br>%H:%M"}])
    fig.update_xaxes(range=[period.iloc[0], period.iloc[1]], showgrid=True, gridcolor="#26394f", gridwidth=1,
                     zeroline=False)
    fig.update_yaxes(title=None, type="category", categoryorder="array", categoryarray=rows,
                     autorange="reversed", showgrid=True, gridcolor="#17253a", gridwidth=1)
    return fig, hidden


def _table(a: HostActivity) -> pd.DataFrame:
    ns = a.new_starts
    link = ns["logon_users"].fillna("") + ns["logon_sources"].map(lambda s: f" from {s}" if isinstance(s, str) else "")
    return pd.DataFrame({
        "Day": ns["day"], "Time": ns["clock"], "Process": ns["proc"],
        "Type": ns["category"].map(CATEGORY_LABELS), "Account": ns["accounts"],
        "Hosts where new in 24 h before": ns["n_hosts_new_24h"], "Hosts that ran it, up to now": ns["hosts_by_now"],
        "Last logon in the 10 min before": link.where(link != "", "none"),
        "Seconds after that logon": ns["secs_after_logon"],
        "Logons in the 10 min before": ns["n_logons_before"],
    })


def _account_table(acc: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "Day": acc["day"], "Time": acc["clock"], "Account": acc["account"], "Type": acc["category"].map(ACCOUNT_LABELS),
        "Program(s) it started then": acc["procs"], "Logged on from": acc["logon_sources"],
        "Seconds after that logon": acc["secs_after_logon"],
    })


def account_note(account: str, firsts: pd.DataFrame | None) -> str:
    """For a tab opened for an account: the hosts it was new to in the period (ProcessStore.account_firsts), the
    latest first, or "" when there are none."""
    if firsts is None or firsts.empty:
        return ""
    live, warm = firsts[firsts["category"] == "account"], firsts[firsts["category"] == "warmup"]
    within = f"within {WINDOW_S // 60} min after logging on to that host"
    warmup = f"first {WARMUP_DAYS} days of process data (warm-up)"
    if live.empty:
        r = warm.iloc[-1]
        return (f"Account new here: {account} ran its first program on {n_of(len(warm), 'host')} {within}, all in "
                f"their {warmup}; the latest on {r['comp']} ({at(int(r['time']))}).")
    named = [f"{r['comp']} ({at(int(r['time']))})" for _, r in live.iloc[::-1].head(3).iterrows()]
    more = n_of(len(live) - 3, "more host") if len(live) > 3 else ""
    note = f"Account new here: {account} ran its first program on {_and(named + ([more] if more else []))} {within}."
    if len(warm):
        note += f" Also on {n_of(len(warm), 'host')} in their {warmup}."
    return note


def soc_status(run: soc.SocRun, a: HostActivity, cuts: pd.DataFrame, account: str | None = None) -> str:
    """The SOC's line under the title, in V5's words: the host's (and the account's) cut-offs in the period, from
    when to when, and the logons into the host its cut-offs blocked, which the tab leaves out."""
    said = []
    for c in cuts.itertuples(index=False):
        what = "isolated" if c.kind == soc.ISOLATE_HOST else "reset"
        when = (f"since {moment(int(c.start_at))}, until {moment(int(c.end_at))}" if c.state == soc.IN_FORCE
                else f"from {moment(int(c.start_at))} to {moment(int(c.end_at))}")
        said.append(f"{LOCK} <b>{c.target}</b> {what} {when}")
    if not said:
        said = [f"{a.host} was not isolated" + (f" nor {account} reset" if account else "") + " in this period"]
    left = (f"The tab leaves out the {n_of(a.n_logons_blocked, 'logon')} into {a.host} that its cut-offs blocked in "
            "this period." if a.n_logons_blocked else f"Its cut-offs blocked no logon into {a.host} in this period.")
    return soc_line(run.mode == soc.MANUAL, "; ".join(said), left)


def _how_to_read(now: int, soc_on: bool = False) -> str:
    soc_text = ("\n- **SOC:** the logons the SOC's cut-offs blocked are left out, as in V5 and V6: in the replay's "
                "world they never happened. Process starts are kept, as the replay removes logons only. A host "
                "isolated or an account reset in the period is named under the title, and a bar along the top of the "
                "timeline shows how long it held." if soc_on else "")
    return (f"- **Known:** only what is known at {moment(now)}; the count of hosts that ran a process stops there "
            f"too, a logon counts as followed by a new process once its {WINDOW_S // 60} min are over, and an "
            "account is new here from its first program on.\n"
            "- **New here:** the first start ever of that process on this host. During a host's first "
            f"{WARMUP_DAYS} days of process data almost everything is new, so those count as warm-up.\n"
            f"- **Rare / widespread:** widespread = new on {SPREAD_K}+ hosts in the 24 h before, usually a software "
            "rollout. The attacker's own tools can spread too, so this cut-off is a display default, not a verdict.\n"
            f"- **Logon:** a remote logon by a human account (clean auth layer); a new process is tied to the last one "
            f"in the {WINDOW_S // 60} min before it.\n"
            f"- **Account new here:** a human account runs its first program on this host within {WINDOW_S // 60} min "
            "after it logged on remotely to this same host: someone starts using a host they had not used before, the "
            "step right after getting in. It is rare: 465 times in the 58 days over the whole network (about 8 a day), "
            "of 34,786 first programs of an account on a host (reports/tv6/account_first_run, without the SOC "
            "replay). During the host's warm-up every account is new there, so those are gray.\n"
            "- Process names are anonymised (P + number), so judge them by how new and how widespread they are. "
            "Times are relative to the start of the data, not wall-clock time. No process data on a day means "
            "unknown, not quiet: process logs cover 11,959 hosts and not every day." + soc_text)


def _root_or_message() -> str | None:
    root = tv6_root()
    missing = missing_inputs(root)
    if missing:
        st.info(f"Process data is not available: {', '.join(missing)} not found under {root}. Build it with "
                "pipeline/run_clean_proc.py and pipeline/run_logon_proc.py (docs/tv6.md), into LANL_OUT, the folder V4 "
                "reads; LANL_DATA can point to a separate copy instead.")
        return None
    return str(root)


def render_for_entity(entity_type: str, entity_id: str, start_day: int, end_day: int, key: str = "v4proc",
                      now: int | None = None) -> None:
    """Inside V4: the profile's entity over V4's days (inclusive relative days), cut at the clock. entity_type and
    entity_id as in InvestigationContext. A host shows that host. A user is an account, not a host: the tab shows the
    hosts it logged on to remotely in those days, the one where most of its logons were followed by a new process
    first and busy shared servers last (process_data.user_destinations), the others in a host picker."""
    if entity_type == "host":
        render_process_tab(entity_id, start_day, end_day, key=key, now=now)
    elif entity_type == "user":
        render_process_tab(None, start_day, end_day, key=key, now=now, account=entity_id)
    else:
        raise ValueError("entity_type must be 'user' or 'host'")


def render_process_tab(host: str | None, start_day: int, end_day: int, focus_time: int | None = None,
                       host_options: list[str] | None = None, key: str = "v4proc", now: int | None = None,
                       account: str | None = None) -> None:
    """The tab for days start_day..end_day (inclusive relative days), cut at the clock. now: the clock value to use;
    default the dashboard clock (dashboard.clock.ensure()). account: show the hosts this account logged on to
    remotely in the period (host and host_options are then ignored)."""
    root = _root_or_message()
    if root is None:
        return
    clock_now = sim_clock.ensure() if now is None else int(now)
    t_lo, t_hi = (int(start_day) - 1) * DAY + 1, min(int(end_day) * DAY, clock_now)
    if t_hi < t_lo:
        st.info(f"Day {start_day} has not started at {moment(clock_now)}, so nothing about it is known yet.")
        st.button(f"Set the clock to the end of day {end_day}", on_click=sim_clock.set_to,
                  args=(int(end_day) * DAY,), key=f"{key}_goto")
        return
    scope = ""
    if account is not None:
        hosts = _account_hosts(root, account, t_lo, t_hi, *_soc())
        if hosts.empty:
            st.info(f"{account} made no remote logon from {at(t_lo)} to {moment(t_hi)}, so there is no destination "
                    "host to show.")
            return
        host, host_options, scope = None, hosts["dst_comp"].tolist(), account
        n_busy = int(hosts["busy"].sum())
        busy = (f" {n_of(n_busy, 'host')} that took more than {BUSY_LOGONS} logons per {WINDOW_S // 60} min from all "
                f"accounts {'comes' if n_busy == 1 else 'come'} last: shared servers, where a new process cannot be "
                "tied to one logon." if n_busy else "")
        new_to = account_note(account, _account_firsts_of(root, account, t_lo, t_hi, *_soc()))
        st.caption(f"Account {account} logged on remotely to {n_of(len(host_options), 'host')} from {at(t_lo)} to "
                   f"{moment(t_hi)}; the host where most of its logons were followed by a new process is listed "
                   f"first.{busy}" + (f" {new_to}" if new_to else ""))
    _render_period(root, host, t_lo, t_hi, clock_now, focus_time, host_options, key, None, scope, account)


def _render_period(root: str, host: str | None, t_lo: int, t_hi: int, now: int, focus_time: int | None,
                   host_options: list[str] | None, key: str, controls=None, scope: str = "",
                   account: str | None = None) -> None:
    """The tab's body for one period. controls: where the time-range choice goes (next to the caller's controls;
    default under the host picker). scope: the account or alert the host options belong to; another one starts again
    from its first host. account: the account the tab was opened for, whose cut-offs the SOC line names too."""
    store = _store(root)
    if host is None:
        options = host_options if host_options else store.hosts()
        if not options:
            st.info("No destination hosts to show for this selection.")
            return
        host = st.selectbox("Host", options, key=f"{key}_host_{scope}" if scope else f"{key}_host",
                            help=f"Most logons followed by a new process first; hosts with more than {BUSY_LOGONS} "
                                 f"logons per {WINDOW_S // 60} min from all accounts (shared servers) last."
                            if host_options else None)
    controls = controls if controls is not None else st.container()   # host first, then the time range
    out, soc_key = _soc()
    run = _run(out, soc_key)
    a = _activity(root, host, int(t_lo), int(t_hi), int(now), out, soc_key)
    cuts = cut_offs(run, now, t_lo, t_hi, host, account) if run is not None else None
    if not a.days_with_proc:
        st.info(f"No process data for {host} from {at(t_lo)} to {moment(t_hi)}. This means unknown, not quiet: "
                "process logs cover 11,959 hosts and not every day.")
        return
    title, subtitle = finding(a)
    st.markdown(heading(title, subtitle), unsafe_allow_html=True)
    acc = _accounts(a)
    if run is not None:
        st.markdown(soc_status(run, a, cuts, account), unsafe_allow_html=True)
    gaps = sorted(set(range(day_of(t_lo), day_of(t_hi) + 1)) - set(a.days_with_proc))
    if gaps:
        st.caption(f"No process data on day(s) {', '.join(map(str, gaps))} in this period: unknown, not quiet.")
    if not a.new_starts.empty or len(acc):
        zoom = focus_range(a)
        choice = WHOLE
        if zoom:
            choice = controls.radio("Time range", [AROUND, WHOLE], horizontal=True, key=f"{key}_range",
                                    help="Around the rare new processes and accounts zooms to where they are (warm-up "
                                         "and widespread ones aside); the whole period runs from the start of the "
                                         "tab's time to the clock.")
        fig, hidden = build_figure(a, focus_time, x_range=zoom if choice == AROUND else None, cuts=cuts)
        st.plotly_chart(fig, width="stretch", key=f"{key}_chart", config={"displayModeBar": False})
        notes = []
        if choice == AROUND:
            end = at(zoom[1]) if day_of(zoom[1]) != day_of(zoom[0]) else at(zoom[1])[-5:]
            notes.append(f"Zoomed to {at(zoom[0])}–{end}, where the rare new processes and accounts are; the period "
                         f"runs from {at(t_lo)} to {moment(t_hi)}.")
        # accounts outside the zoom: all in warm-up, since the zoom holds every other one
        acc_out = int((~acc["time"].between(*zoom)).sum()) if choice == AROUND else 0
        if hidden or acc_out:
            where = " in this range" if choice == AROUND else ""   # the zoom holds every rare one
            what = " and ".join(x for x in (
                f"{hidden} more widespread or warm-up {'process' if hidden == 1 else 'processes'}" if hidden else "",
                f"{n_of(acc_out, 'account')} new here during warm-up" if acc_out else "") if x)
            notes.append(f"{what} {'is' if hidden + acc_out == 1 else 'are'} not drawn{where}; the "
                         f"{'tables list' if len(acc) else 'table lists'} all.")
        busy = a.new_starts["n_logons_before"].median()
        if busy > BUSY_LOGONS:
            notes.append(f"This host receives many logons (median {busy:,.0f} in the 10 min before a new process), "
                         "so a new process cannot be tied to one logon.")
        if notes:
            st.caption(" ".join(notes))
    if a.account_firsts is None:
        st.caption(f"Accounts new here are not shown: {OPTIONAL['account_first_run']} is not built. Build it with "
                   "pipeline/run_account_first_run.py (docs/tv6.md), about 2 s.")
    names = ["Table: every new process"] + (["Table: accounts new here"] if len(acc) else []) + ["How to read this tab"]
    table, *acc_tab, notes_tab = st.tabs(names)
    with table:
        if a.new_starts.empty:
            st.caption("No process started here for the first time in this period.")
        else:
            st.dataframe(_table(a), hide_index=True, width="stretch")
    for tab in acc_tab:
        with tab:
            st.dataframe(_account_table(acc), hide_index=True, width="stretch")
    with notes_tab:
        st.markdown(_how_to_read(now, run is not None))


@st.cache_data(show_spinner=False)
def _resolve(root: str, entity_type: str, entity_id: str, time_seconds: int, out: str | None = None, soc_key=None):
    return resolve_context(_store(root), entity_type, entity_id, time_seconds, run=_run(out, soc_key))


def render_from_context(ctx, key: str = "v4proc_ctx") -> None:
    """From a V3 alert. ctx is the InvestigationContext (entity_type 'user' | 'host', entity_id, time_seconds) set by
    the alert queue. The alert exists once its hour is scored (raised_at); the tab then covers LOOK_BACK_H before the
    alert (where V5's and V6's spread starts) up to the clock, with the flagged hour shaded."""
    root = _root_or_message()
    if root is None:
        return
    t_alert = int(ctx.time_seconds)
    who = ctx.entity_id if ctx.entity_type == "host" else f"account {ctx.entity_id}"
    clock_now = sim_clock.ensure()
    raised = raised_at(t_alert)
    if clock_now < raised:
        st.info(f"No alert on {who} yet at {moment(clock_now)}. It is raised at {moment(raised)}, once the hour it "
                "flags has been scored, so there is nothing to show until then.")
        st.button("Set the clock to the alert", on_click=sim_clock.set_to, args=(raised,), key=f"{key}_goto")
        return
    c1, c2 = st.columns(2)
    show = c1.radio("Show", [LIVE, AT_ALERT], horizontal=True, key=f"{key}_show",
                    help="Live follows the clock. The other keeps the moment the alert was raised.")
    now = clock_now if show == LIVE else raised
    host, options, day = _resolve(root, ctx.entity_type, ctx.entity_id, t_alert, *_soc())
    hour = (t_alert - 1) % DAY // 3600
    if ctx.entity_type == "user" and host is None:
        st.info(f"{ctx.entity_id} made no remote logon in hour {hour} of day {day}, so there is no "
                "destination host to show.")
        return
    t_lo = start_of(t_alert)
    lead = (f"Alert on account {ctx.entity_id}, day {day} hour {hour}: it logged on to "
            f"{n_of(len(options), 'host')} that hour, listed with the one where most logons were followed by a new "
            f"process first and shared servers (more than {BUSY_LOGONS} logons per {WINDOW_S // 60} min from all "
            "accounts) last. " if ctx.entity_type == "user" else "")
    new_to = account_note(ctx.entity_id, _account_firsts_of(root, ctx.entity_id, t_lo, now, *_soc())) \
        if ctx.entity_type == "user" else ""
    st.caption(f"{lead}From {at(t_lo)} ({LOOK_BACK_H:g} h before the alert, where the spread in V5 and V6 starts) "
               f"to {moment(now)}." + (f" {new_to}" if new_to else ""))
    _render_period(root, host if len(options) == 1 else None, t_lo, now, now, t_alert, options, key, c2,
                   scope=f"{ctx.entity_type}_{ctx.entity_id}_{t_alert}",
                   account=ctx.entity_id if ctx.entity_type == "user" else None)


def render() -> None:
    """Standalone preview of the process tab with V4's choices (render_for_entity), until it is wired into V4."""
    st.header("V4 · Process tab")
    root = _root_or_message()
    if root is None:
        return
    store = _store(root)
    lo, hi = store.day_range()
    row = st.container(horizontal=True, gap="medium")
    kind = row.radio("Profile type", ["Host", "User"], horizontal=True, key="v4proc_prev_kind")
    if kind == "Host":
        hosts = store.hosts()
        entity = row.selectbox("Host", hosts, index=hosts.index("C1215") if "C1215" in hosts else 0,
                               key="v4proc_prev_host", width=200)
    else:
        entity = row.text_input("Account", value="U8946@DOM1", key="v4proc_prev_user", width=200).strip()
    days = row.slider("Relative day range", lo, hi, (9, 9), key="v4proc_prev_days", width=320)
    if not entity:
        st.info("Enter an account.")
        return
    render_for_entity(kind.lower(), entity, days[0], days[1], key="v4proc_prev")
