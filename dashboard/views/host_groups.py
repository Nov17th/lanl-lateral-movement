"""V6 · Machine groups: which groups of machines have the accounts in this spread reached?

User: SOC analyst. Decision: isolate whole groups early, not only the hosts already seen; later, the groups with
the most reached hosts. The page reads top-down like V5: a title that states the finding and a subtitle that says
what to do; the account x group matrix (rows = accounts the spread moved through, columns = machine groups, then
shared servers and ungrouped hosts in gray, number = hosts reached, amber dot = a new process right after the
logon); the groups to isolate, in order; the details and the red team evaluation in expanders.
The spread is the team's tree (analysis/spread.py, as in V5), as known at the dashboard's clock; the groups are the
map of the clock's day, built from the 14 days before it (see dashboard/group_data.py). Once the closed-loop SOC
replay runs (docs/soc-loop.md), the tree leaves out the logons its cut-offs blocked, a line over the matrix names the
spread's cut-offs, those in force and those lifted, from when to when (V5's words, spread_data.soc_words), and a box
marks the cells and a column counts the groups' hosts it keeps isolated.
Entry points: render() as a page, with V5's start (spread_graph.choose_start, under keys of its own) when no alert
from the queue is followed; render_from_context(st.session_state["investigation_context"]) from V3.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard.ui import view_header

from analysis.spread import LOOK_BACK_H, WINDOW_H
from dashboard import clock as sim_clock
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.clock import moment
from dashboard.group_data import (MAP_DAYS, SERVERS, UNGROUPED, GroupStore, Spread, clock, evidence,
                                  missing_inputs, tree_start)
from dashboard.page_text import CUT_COLOR, LOCK, MUTED, heading, mark, n_of, soc_line
from dashboard.process_data import WARMUP_DAYS, WINDOW_S, tv6_root
from dashboard.spread_data import raised_at, soc_words
from dashboard.lanl_data import data_root
from dashboard.style import AMBER, style_figure
from dashboard.appearance import palette, themed_text
from dashboard.views.spread_graph import choose_start

# Hosts reached per cell, in 4 ordered bins. Ordinal ramps (dataviz reference palette, validated with --ordinal; the
# lightest step clears 2:1 on white): blue for machine groups, gray for shared servers and ungrouped hosts, which are
# context, not one unit to isolate.
BINS = [(1, 1, "1"), (2, 3, "2–3"), (4, 9, "4–9"), (10, None, "10+")]
RAMP = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]          # blue steps 250/400/550/700
GRAY_RAMP = ["#a3acb9", "#7f8a9a", "#576272", "#343c48"]
INK, WHITE = "#172033", "#ffffff"
TEXT_ON = [INK, INK, WHITE, WHITE]   # the number's colour in each bin: at least 4.6:1 on both ramps
CELL_W, CELL_H = 84, 34              # px per column and per row, so cells read as a matrix, not as bars
GAP = 0.45                           # space, in columns, between the groups and the two context columns
FIG_W, LABEL_W = 980, 170            # the page's width for the chart, and the room the account names take
LIVE, AT_ALERT = "Live", "When the alert was raised"   # the same choice as V5
MAX_ACCOUNTS = 25
MAX_GROUPS = 11                      # columns stay >= 60 px wide, so their labels fit; the rest are in the table


@st.cache_resource(show_spinner=False)
def _store(root: str, out: str) -> GroupStore:
    return GroupStore(root, out)


@st.cache_resource(show_spinner="Fetching the logons…", max_entries=32)  # shared, never changed: no copy per run
def _events(root: str, out: str, seed_type: str, seed: str, start: int) -> list:
    return _store(root, out).events(seed_type, seed, start)


def _soc_key(out: str):
    """The session's SOC replay as a cache key (soc_replay.session_key); None before its inputs exist."""
    return None if sr.missing_inputs(out) else sr.session_key(st.session_state)


def _soc_run(out: str, soc_key) -> soc.SocRun | None:
    return None if soc_key is None else sr.run_for(out, soc_key)


@st.cache_data(show_spinner=False, max_entries=64)
def _spread(root: str, out: str, seed_type: str, seed: str, t_alert: int | None, now: int, soc_key=None) -> Spread:
    evts = _events(root, out, seed_type, seed, tree_start(t_alert))
    return _store(root, out).spread(seed_type, seed, t_alert, now, evts=evts, run=_soc_run(out, soc_key))


def _bin(n: int) -> int:
    for i, (lo, hi, _) in enumerate(BINS):
        if n >= lo and (hi is None or n <= hi):
            return i
    return 0


_n = n_of


def map_note(sp: Spread) -> str:
    """Which group map the view uses: the clock's day's, and the days it is built from."""
    if sp.map_window is None:
        return f"No machine-group map on day {sp.map_day} (it needs earlier days): every host is ungrouped."
    a, b = sp.map_window
    return f"Machine groups: day {sp.map_day}'s map, built from " + (f"day {a}." if a == b else f"days {a}–{b}.")


def finding(sp: Spread, gt: pd.DataFrame, who: str, now: int) -> tuple[str, str]:
    """The title (what the spread has reached, as known at now) and the subtitle (which groups to isolate first,
    what is left host by host, whether a new process ran right after the logon)."""
    groups = gt[gt["is_group"]]
    k, n = len(groups), len(sp.hosts)
    reached = gt.set_index("column")["hosts_reached"]
    rest = [_n(int(reached[c]), w) for c, w in ((SERVERS, "shared server"), (UNGROUPED, "ungrouped host"))
            if c in reached.index]
    title = f"By {moment(now)}, the spread from {who} had reached {_n(n, 'host')}"
    if not k:
        title += ", none of them in a machine group"
    elif not rest:
        title += f", all in {_n(k, 'machine group')}"
    else:
        title += f": {int(groups['hosts_reached'].sum())} in {_n(k, 'machine group')}, " + ", ".join(rest)

    parts = []
    if k:
        named = [f"<b>{r.column}</b> ({int(r.hosts_reached)} of {int(r.hosts_in_group):,} hosts reached)"
                 for r in groups.head(3).itertuples()]
        size = int(groups["hosts_in_group"].sum())
        if k == 1:
            parts.append(f"Isolate {named[0]}")
        else:
            more = f" and {k - 3} more" if k > 3 else ""
            parts.append(f"Isolate first {named[0]}, then {', '.join(named[1:])}{more}: {size:,} hosts in all")
    if rest:
        parts.append(f"check the {_n(n - int(groups['hosts_reached'].sum()), 'host')} outside any group one by "
                     "one in V4")
    known = sp.hosts["new_proc"].dropna()
    n_new = int(known.astype(bool).sum())
    if n_new:
        parts.append(f"{mark(AMBER)} a new process started within {WINDOW_S // 60} min after the logon on "
                     f"{_n(n_new, 'host')}")
    elif len(known):
        parts.append(f"no new process right after the logon on the {_n(len(known), 'host')} with process data")
    else:
        parts.append(f"new processes: not known yet (no process data, or a host's first {WARMUP_DAYS} days of it)")
    sub = "; ".join(parts)
    return title, sub[0].upper() + sub[1:] + "."


def matrix_cells(sp: Spread, max_accounts: int = MAX_ACCOUNTS, max_groups: int = MAX_GROUPS):
    """What the matrix draws: (accounts, group columns, context columns, x position per column, cells, hidden
    accounts, hidden groups). cells: one row per non-empty cell (account, column, i, x, bin, n_hosts, n_new_proc,
    hosts, first_t)."""
    m = sp.matrix
    acc_tot = m.groupby("account")["n_hosts"].sum()
    accounts = [a for a in sp.accounts if a in acc_tot.nlargest(max_accounts).index]
    col_tot = m[~m["column"].isin([SERVERS, UNGROUPED])].groupby("column")["n_hosts"].sum()
    keep = set(col_tot.nlargest(max_groups).index)
    groups = [c for c in sp.columns if c in keep]
    context = [c for c in (SERVERS, UNGROUPED) if c in sp.columns]
    xpos = {c: float(j) for j, c in enumerate(groups)}
    xpos.update({c: len(groups) + (GAP if groups else 0) + k for k, c in enumerate(context)})
    row = {a: i for i, a in enumerate(accounts)}
    cells = m[m["account"].isin(accounts) & m["column"].isin(xpos)].copy()
    cells["i"] = cells["account"].map(row)
    cells["x"] = cells["column"].map(xpos)
    cells["bin"] = cells["n_hosts"].map(lambda v: _bin(int(v)))
    cells = cells.sort_values(["i", "x"]).reset_index(drop=True)
    return accounts, groups, context, xpos, cells, len(acc_tot) - len(accounts), len(col_tot) - len(groups)


def _hover(r, group_sizes: dict) -> str:
    size = f" of {group_sizes[r.column]}" if r.column in group_sizes else ""
    hosts = r.hosts if r.hosts.count(",") < 12 else ", ".join(r.hosts.split(", ")[:12]) + ", …"
    cut = f"Isolated now by the SOC: {int(r.n_isolated)}<br>" if getattr(r, "n_isolated", 0) else ""
    return (f"<b>{r.account}</b> → {r.column}<br>Hosts reached: {r.n_hosts}{size}<br>"
            f"With a new process ≤10 min after the logon: {r.n_new_proc}<br>{cut}"
            f"First reached: {clock(r.first_t)}<br>{hosts}")


def _steps(ramp: list[str]) -> list:
    """A discrete colorscale: bin k (z = k) gets ramp[k]."""
    n, scale = len(ramp), []
    for k, c in enumerate(ramp):
        scale += [[k / n, c], [(k + 1) / n, c]]
    return scale


def build_figure(sp: Spread, group_sizes: dict, max_accounts: int = MAX_ACCOUNTS, max_groups: int = MAX_GROUPS):
    """Account x group matrix: a number in each cell (hosts reached), blue for machine groups, gray for the context
    columns, an amber dot where a new process ran right after the logon, and a box, in the ink V5 draws its cut-offs
    in, where the SOC keeps some of the cell's hosts isolated now. Returns (figure, hidden accounts, hidden group
    columns)."""
    accounts, groups, context, xpos, cells, hid_a, hid_g = matrix_cells(sp, max_accounts, max_groups)
    n = len(accounts)
    fig = go.Figure()
    for cols, ramp, name in ((groups, RAMP, "Machine groups"), (context, GRAY_RAMP, "Outside any group")):
        if not cols:
            continue
        z = np.full((n, len(cols)), np.nan)
        hover = np.full(z.shape, "", dtype=object)
        for r in cells[cells["column"].isin(cols)].itertuples(index=False):
            j = cols.index(r.column)
            z[r.i, j], hover[r.i, j] = r.bin, _hover(r, group_sizes)
        fig.add_trace(go.Heatmap(
            z=z, x=[xpos[c] for c in cols], y=list(range(n)), zmin=-0.5, zmax=len(BINS) - 0.5, name=name,
            colorscale=_steps(ramp), showscale=False, xgap=2, ygap=2, hoverongaps=False, customdata=hover,
            hovertemplate="%{customdata}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=cells["x"], y=cells["i"], mode="text", text=cells["n_hosts"].astype(str), name="Hosts reached",
        textfont={"color": [TEXT_ON[b] for b in cells["bin"]], "size": 13}, hoverinfo="skip", showlegend=False))
    new = cells[cells["n_new_proc"] > 0]
    if len(new):
        fig.add_trace(go.Scatter(
            x=new["x"] + 0.33, y=new["i"] - 0.26, mode="markers", name="New process after the logon",
            marker={"color": AMBER, "size": 9, "line": {"color": WHITE, "width": 2}},
            hovertext=[f"{r.account} → {r.column}: a new process started within {WINDOW_S // 60} min after the "
                       f"logon on {_n(int(r.n_new_proc), 'host')}" for r in new.itertuples(index=False)],
            hoverinfo="text", showlegend=False))
    cut = cells[cells["n_isolated"] > 0] if "n_isolated" in cells else cells.iloc[0:0]
    if len(cut):   # top left, across from the new-process dot: a square, as V5 boxes an isolated host
        fig.add_trace(go.Scatter(
            x=cut["x"] - 0.33, y=cut["i"] - 0.26, mode="markers", name="Isolated now",
            marker={"symbol": "square-open", "color": CUT_COLOR, "size": 9, "line": {"color": CUT_COLOR, "width": 2}},
            hovertext=[f"{r.account} → {r.column}: the SOC keeps {int(r.n_isolated)} of the {_n(int(r.n_hosts), 'host')}"
                       " isolated now" for r in cut.itertuples(index=False)],
            hoverinfo="text", showlegend=False))
    span = len(groups) + len(context) + (GAP if groups and context else 0)
    cell_w = min(CELL_W, (FIG_W - LABEL_W) / max(span, 1))
    size_line = cell_w >= 58         # the group's size under its name, when the column has room for it
    ticks = [xpos[c] for c in groups + context]
    labels = ([f"<b>{g}</b><br><span style='color:{MUTED};font-size:11px'>{group_sizes[g]:,} hosts</span>"
               if g in group_sizes and size_line else f"<b>{g}</b>" for g in groups]
              + ["<span style='font-size:11px'>Shared<br>servers</span>" if c == SERVERS
                 else "<span style='font-size:11px'>Ungrouped<br>hosts</span>" for c in context])
    style_figure(fig)
    fig.update_layout(
        width=int(max(460, LABEL_W + cell_w * span)), height=int(84 + CELL_H * max(n, 1)), showlegend=False,
        margin={"l": 10, "r": 10, "t": 70, "b": 10}, plot_bgcolor=palette()["panel"])
    fig.update_xaxes(side="top", tickvals=ticks, ticktext=labels, tickangle=0, showgrid=False, zeroline=False,
                     range=[-0.5, (max(ticks) if ticks else 0) + 0.5], fixedrange=True, ticks="")
    fig.update_yaxes(tickvals=list(range(n)), ticktext=accounts, autorange="reversed", showgrid=False,
                     zeroline=False, fixedrange=True, automargin=True, ticks="")
    fig.add_annotation(text="<b>Account</b>", xref="paper", yref="paper", x=0, y=1, xanchor="right",
                       yanchor="bottom", xshift=-8, yshift=8, showarrow=False, font={"color": MUTED, "size": 13})
    return fig, hid_a, hid_g


def legend_html(has_context: bool, has_new: bool, has_isolated: bool = False) -> str:
    """The key under the matrix, written out (Plotly's colorbar shows a continuous scale, not 4 steps)."""
    def chip(color: str, label: str) -> str:
        return (f"<span style='display:inline-block;width:0.9em;height:0.9em;background:{color};border-radius:2px;"
                f"vertical-align:-0.1em;margin:0 0.25em 0 0.6em'></span>{label}")
    parts = ["Hosts reached:" + "".join(chip(c, b[2]) for c, b in zip(RAMP, BINS))]
    if has_context:
        parts.append(chip(GRAY_RAMP[1], "gray: shared servers and ungrouped hosts, not one unit to isolate"))
    if has_new:
        parts.append(f"{mark(AMBER)} a new process started within {WINDOW_S // 60} min after the logon")
    if has_isolated:
        parts.append(f"{mark(CUT_COLOR, '▢')} some of the hosts isolated now by the SOC")
    return themed_text(f"<div style='font-size:0.85rem;color:{MUTED};line-height:1.8;margin-bottom:1.2rem'>"
            f"{' · '.join(parts)}</div>")


def groups_table(gt: pd.DataFrame, soc_on: bool = False) -> pd.DataFrame:
    """The isolation table as shown: groups first in the order to isolate, then the context rows; blanks, not
    'None', where a value does not apply. soc_on: with the SOC replay, a column of the reached hosts it keeps
    isolated now; it stays while the replay runs, so it does not come and go with the clock."""
    def known(r) -> str:
        if not r.reached_with_proc_data:
            return "not known"
        return f"{r.reached_new_process} of {r.reached_with_proc_data}"
    dash = "–"
    cut = ({"Isolated now": [f"{LOCK} {int(v)}" if v else "" for v in gt["isolated_now"]]}
           if soc_on and "isolated_now" in gt else {})
    return pd.DataFrame({
        "Group": gt["column"],
        "Hosts in group": [f"{int(v):,}" if g else dash for v, g in zip(gt["hosts_in_group"], gt["is_group"])],
        "Reached": gt["hosts_reached"].astype(int),
        **cut,
        "Share reached": gt["share_reached"].astype(float),
        "New process after the logon": [known(r) for r in gt.itertuples(index=False)],
        "First reached": gt["first_reached"],
        "Hosts isolated, cumulative": [f"{int(v):,}" if g else dash
                                       for v, g in zip(gt["cumulative_hosts_to_isolate"], gt["is_group"])],
        "Reached hosts": gt["hosts"],
    })


def _evidence_text(ev: pd.DataFrame, n_groups_now: int) -> str | None:
    if ev.empty:
        return None
    stage = "1" if n_groups_now <= 1 else "2-3" if n_groups_now <= 3 else "4-10" if n_groups_now <= 10 else "> 10"
    parts = []
    for r in ev.itertuples(index=False):
        mark = "**" if str(r.groups_touched) == stage else ""
        parts.append(f"{mark}{r.groups_touched} touched: {r.hit_rate:.0%} vs {r.random:.0%} at random, "
                     f"~{r.median_hosts_in_touched_groups:.0f} hosts{mark}")
    return (f"**Red team evidence (each event on its own day's map, from the {MAP_DAYS} days before):** on the "
            "same day, the attacker's next new target was inside the groups it had already touched — "
            + "; ".join(parts) + ". "
            f"This spread has touched **{n_groups_now}** group(s): "
            + ("isolating them is selective." if n_groups_now <= 10
               else "isolating all of them is barely better than random; start with the groups that have the most "
                    "reached hosts and new processes."))


def render_spread(root: str, out: str, seed_type: str, seed: str, t_alert: int | None, key: str = "v6",
                  note: str | None = None, controls=None, show: str | None = None) -> None:
    """The view for an alert on seed (a host or an account) at t_alert, as known at the dashboard's clock. The alert
    exists once its hour is scored (raised_at); the tree starts LOOK_BACK_H before the alert. With t_alert None there
    is no alert, as V5's live start: the tree starts at the first second of the data and is shown live. note: where
    the alert comes from, shown over the view. controls: the row that already holds how the start was chosen
    (spread_graph.choose_start), for the time choice; show fixes Live or When the alert was raised, None lets the
    user choose, as in V5's render_spread."""
    who = seed if seed_type == "host" else f"account {seed}"
    clock_now = sim_clock.ensure()
    if t_alert is None:
        raised, show = 0, LIVE   # no alert to wait for: the spread from day 1, live
    else:
        raised = raised_at(t_alert)
    if clock_now < raised:
        st.info(f"No alert on {who} yet at {moment(clock_now)}. It is raised at {moment(raised)}, once its hour has "
                "been scored, so there is no spread to show until then.")
        st.button("Set the clock to the alert", on_click=sim_clock.set_to, args=(raised,), key=f"{key}_goto")
        return
    if show is None:
        row = controls if controls is not None else st.container(horizontal=True, gap="medium", key=f"{key}_row")
        show = row.radio("Show", [LIVE, AT_ALERT], horizontal=True, key=f"{key}_show",
                         help="Live follows the clock. The other keeps the moment the alert was raised.")
    now = clock_now if show == LIVE else raised
    store = _store(root, out)
    soc_key = _soc_key(out)
    run = _soc_run(out, soc_key)
    sp = _spread(root, out, seed_type, seed, None if t_alert is None else int(t_alert), int(now), soc_key)
    since = "the first second of the data" if t_alert is None else f"{LOOK_BACK_H:g} h before the alert"
    st.caption((f"{note} · " if note else "")
               + f"Spread from {clock(sp.t0)} ({since}) to {moment(now)}, the same tree as V5. {map_note(sp)}")
    by = "from this host" if seed_type == "host" else "by this account"
    if sp.hosts.empty:
        if run is not None:
            st.markdown(soc_status(run, sp, now), unsafe_allow_html=True)
        st.info(f"No remote logon {by} between {clock(sp.t0)} and {moment(now)}, so the spread reached no host.")
        return
    sizes = store.group_summary(sp.map_day).set_index("group_id")["n_hosts"].to_dict()
    gt = store.group_table(sp)
    summary = st.columns(3)
    summary[0].metric("Hosts reached", len(sp.hosts))
    summary[1].metric("Machine groups reached", int(gt.is_group.sum()))
    summary[2].metric("Accounts in the spread", sp.matrix.account.nunique())
    title, subtitle = finding(sp, gt, who, now)
    st.markdown(heading(title, subtitle), unsafe_allow_html=True)
    if run is not None:
        st.markdown(soc_status(run, sp, now), unsafe_allow_html=True)
    fig, hid_a, hid_g = build_figure(sp, sizes)
    st.plotly_chart(fig, width="content", key=f"{key}_fig", config={"displayModeBar": False})
    st.markdown(legend_html(bool(set(sp.columns) & {SERVERS, UNGROUPED}), bool(sp.matrix["n_new_proc"].gt(0).any()),
                            bool(sp.matrix["n_isolated"].gt(0).any())), unsafe_allow_html=True)
    if hid_a or hid_g:
        hidden = " and ".join(x for x in (_n(hid_a, "more account") if hid_a else "",
                                          _n(hid_g, "more group") if hid_g else "") if x)
        st.caption(f"The matrix shows the {MAX_ACCOUNTS} accounts and {MAX_GROUPS} groups with the most reached "
                   f"hosts; {hidden}, with fewer hosts reached, {'is' if hid_a + hid_g == 1 else 'are'} only in the "
                   "tables below.")

    st.markdown("#### Groups to isolate, in this order")
    st.dataframe(groups_table(gt, run is not None), hide_index=True, width="stretch", column_config={
        "Hosts in group": st.column_config.TextColumn(alignment="right"),
        "Isolated now": st.column_config.TextColumn(
            alignment="right", help="Reached hosts the SOC keeps isolated at the clock (the SOC replay)"),
        "Share reached": st.column_config.ProgressColumn(format="percent", min_value=0.0, max_value=1.0,
                                                         color="#1b64be"),
        "New process after the logon": st.column_config.TextColumn(
            alignment="right", help=f"Reached hosts where a process never seen there started within "
                                    f"{WINDOW_S // 60} min after the logon, of those with process data"),
        "Hosts isolated, cumulative": st.column_config.TextColumn(alignment="right")})
    st.caption("Groups first, most hosts reached first. Shared servers and ungrouped hosts come last: they are not one "
               "unit you can isolate together, so decide host by host.")

    with st.expander("How this view is built"):
        st.markdown(
            f"- **Spread:** the team's tree (`analysis/spread.py`, the one V5 draws). Hop 1 is every remote logon "
            f"{by}, from {LOOK_BACK_H:g} h before the alert, or from day 1 when started live without an alert; "
            "later hops follow only an account's first remote logon "
            f"to a host (a new edge), within {WINDOW_H:g} h after the source host was reached; each host counts once, "
            "at its earliest time. Only logons up to the clock are used.\n"
            f"- **Machine groups:** guessed from which accounts use which hosts, rebuilt each day at 00:00 from the "
            f"{MAP_DAYS} days before it only (`analysis/machine_groups_rolling.py`), so the map uses nothing the "
            "analyst could not have seen at the clock. A guess from behaviour, not a real inventory. The map changes "
            "from one day to the next (about a quarter of the hosts move to another group), so group names hold for "
            "one day only; a host with no logon in those days is ungrouped. On day 1 there is no map yet.\n"
            f"- **New process:** a process never seen on that host started within {WINDOW_S // 60} min after the "
            f"logon that reached it. Not known for hosts without process data that day, in their first "
            f"{WARMUP_DAYS} days of process data, or reached less than {WINDOW_S // 60} min before the clock.\n"
            "- **Matrix:** rows are the accounts the spread moved through, in order of first contact; columns are "
            "the groups in order of first contact, then shared servers and ungrouped hosts. Hover a cell for its "
            "hosts.\n"
            "- **SOC:** once the SOC replay runs (`docs/soc-loop.md`), the spread leaves out the logons its cut-offs "
            "blocked, as V5's tree does: in the replay's world they never happened. The line over the matrix names "
            "the cut-offs of the spread's hosts and accounts since the spread's start, those in force first, then "
            "the lifted ones, from when to when, in V5's words. A box marks the cells with hosts the SOC keeps "
            "isolated at the clock, and the table counts them per group.")
    with st.expander("Table view of the matrix"):
        st.dataframe(sp.matrix.assign(first_reached=sp.matrix["first_t"].map(clock)).drop(columns=["first_t"]),
                     hide_index=True, width="stretch")
    txt = _evidence_text(evidence(store.summary), int(gt["is_group"].sum()))
    if txt:
        with st.expander("Does isolating whole groups pay off? (evaluation with the red team labels)"):
            st.caption("Not something an analyst on shift has: it is measured afterwards, with the red team labels "
                       "of the whole period, on the same daily maps (analysis/machine_groups_rolling.py), not on "
                       "this spread. It only tells how far the groups can be trusted.")
            st.markdown(txt)


def soc_status(run: soc.SocRun, sp: Spread, now: int) -> str:
    """The SOC's line over the matrix, V5's (spread_data.soc_words): the cut-offs of the spread's hosts (the start
    and the hosts its logons came from included) and accounts since the spread's start, those in force with until
    when, then the lifted ones, from when to when."""
    h = sp.hosts
    hosts = set(h["host"]) | set(h["via_host"]) | ({sp.seed} if sp.seed_type == "host" else set())
    accounts = set(sp.accounts) | ({sp.seed} if sp.seed_type != "host" else set())
    said, after = soc_words(run, now, hosts, accounts, sp.t0, noun="spread")
    return soc_line(run.mode == soc.MANUAL, said, after)


def flagged(t_alert: int, what: str = "hour") -> str:
    """What an alert points at, in V5's words: the hour that holds t_alert (an alert from the queue or the replay),
    or one step (what='step', a red team example)."""
    if what == "step":
        return f"the step at {clock(t_alert)}"
    return f"the hour from {clock(t_alert)} to {clock(int(t_alert) + 3600)}"


def render_from_context(ctx, key: str = "v6_ctx", note: str | None = None) -> None:
    """From a V3 alert: InvestigationContext(entity_type 'user' | 'host', entity_id, time_seconds), time_seconds being
    the first second of the flagged hour (as V5 reads it). The spread starts at the alerted host or account itself."""
    roots = _roots_or_stop()
    if roots is not None:
        render_spread(*roots, ctx.entity_type, ctx.entity_id, int(ctx.time_seconds), key=key, note=note)


def _roots_or_stop() -> tuple[str, str] | None:
    """(TV6's data folder, LANL_OUT), or None after saying what is missing."""
    out = data_root()
    if out is None:
        st.error("Set LANL_OUT to the data folder (the one holding clean/ and analysis/), as for V5.")
        return None
    root = tv6_root()
    missing = missing_inputs(root, out)
    if missing:
        st.error("Missing inputs: " + ", ".join(missing) + ". Build them with pipeline/run_logon_proc.py, "
                 "analysis/machine_groups.py and then analysis/machine_groups_rolling.py (docs/tv6.md), and with "
                 "`python analysis/spread.py --out $LANL_OUT` for the tree's logon table, as for V5.")
        return None
    return str(root), str(out)


def render() -> None:
    view_header("V6")
    roots = _roots_or_stop()
    if roots is None:
        return
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and st.toggle("Start from the alert selected in the alert queue", value=True, key="v6_use_ctx"):
        kind = "host" if ctx.entity_type == "host" else "account"
        render_from_context(ctx, note=f"Alert from the alert queue on {kind} **{ctx.entity_id}**: it flags "
                                      f"{flagged(int(ctx.time_seconds))}")
        return
    # V5's start, under V6's own keys: a red team example, or any host or account seen so far, live from day 1
    # (t_alert None) or at one of the replay's alerts on it
    start = choose_start(roots[1], "v6")
    if start is None:
        return
    seed_type, seed, t_alert, what, show, row = start
    who = seed if seed_type == "host" else f"account {seed}"
    note = (None if t_alert is None else
            f"{'Red team example (evaluation)' if what == 'step' else 'Alert'} on {who}: it flags "
            f"{flagged(t_alert, what)}")
    render_spread(*roots, seed_type, seed, t_alert, key="v6_manual", note=note, controls=row, show=show)
