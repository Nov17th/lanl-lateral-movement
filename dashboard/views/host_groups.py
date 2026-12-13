"""V6 · Machine groups: which groups of machines have the accounts in this spread reached?

User: SOC analyst. Decision: isolate whole groups early, not only the hosts already seen; later, the groups with
the most reached hosts. Rows = accounts the spread moved through, columns = machine groups (then shared servers
and ungrouped hosts), cell = hosts reached.
Entry points: render() as a page; render_from_context(st.session_state["investigation_context"]) from V3.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.group_data import (SERVERS, UNGROUPED, GroupStore, Spread, clock, data_root_from_env, evidence,
                                  missing_inputs)
from dashboard.style import style_figure

# Ordinal blue ramp (dataviz reference palette, steps 250/400/550/700): on a light surface an ordinal ramp
# starts no lighter than step 250 so the lightest cell still separates from the background.
BINS = [(1, 1, "1 host"), (2, 3, "2–3"), (4, 9, "4–9"), (10, None, "10+")]
RAMP = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
HORIZONS = {"24 h after the seed": 86400, "3 days": 3 * 86400, "7 days": 7 * 86400, "Until day 58": None}
MAX_ACCOUNTS = 25
MAX_GROUPS = 20


@st.cache_resource(show_spinner=False)
def _store(root: str) -> GroupStore:
    return GroupStore(root)


@st.cache_data(show_spinner=False)
def _spread(root: str, seed: str, seed_time: int, horizon_s: int | None) -> Spread:
    return _store(root).spread(seed, seed_time, horizon_s=horizon_s)


def _bin(n: int) -> int:
    for i, (lo, hi, _) in enumerate(BINS):
        if n >= lo and (hi is None or n <= hi):
            return i
    return 0


def _column_label(col: str, sizes: dict) -> str:
    return f"{col} ({sizes[col]})" if col in sizes else col


def build_figure(sp: Spread, group_sizes: dict, max_accounts: int = MAX_ACCOUNTS, max_groups: int = MAX_GROUPS):
    """Account x group matrix. Returns (figure, hidden accounts, hidden group columns)."""
    m = sp.matrix
    acc_tot = m.groupby("account")["n_hosts"].sum()
    accounts = [a for a in sp.accounts if a in acc_tot.nlargest(max_accounts).index]
    col_tot = m[~m["column"].isin([SERVERS, UNGROUPED])].groupby("column")["n_hosts"].sum()
    keep_groups = set(col_tot.nlargest(max_groups).index)
    columns = [c for c in sp.columns if c in keep_groups or c in (SERVERS, UNGROUPED)]
    sub = m[m["account"].isin(accounts) & m["column"].isin(columns)]

    z = np.full((len(accounts), len(columns)), np.nan)
    hover = np.full(z.shape, "", dtype=object)
    ai = {a: i for i, a in enumerate(accounts)}
    ci = {c: j for j, c in enumerate(columns)}
    for r in sub.itertuples(index=False):
        i, j = ai[r.account], ci[r.column]
        z[i, j] = _bin(int(r.n_hosts))
        size = f" of {group_sizes[r.column]}" if r.column in group_sizes else ""
        hosts = r.hosts if r.hosts.count(",") < 12 else ", ".join(r.hosts.split(", ")[:12]) + ", …"
        hover[i, j] = (f"<b>{r.account}</b> → {r.column}<br>Hosts reached: {r.n_hosts}{size}<br>"
                       f"With a new process ≤10 min after the logon: {r.n_new_proc}<br>"
                       f"First reached: {clock(r.first_t)}<br>{hosts}")
    n = len(BINS)
    colorscale = []
    for k, c in enumerate(RAMP):
        colorscale += [[k / n, c], [(k + 1) / n, c]]
    fig = go.Figure(go.Heatmap(
        z=z, x=[_column_label(c, group_sizes) for c in columns], y=accounts, zmin=-0.5, zmax=n - 0.5,
        colorscale=colorscale, xgap=2, ygap=2, hoverongaps=False, customdata=hover,
        hovertemplate="%{customdata}<extra></extra>",
        colorbar={"title": {"text": "Hosts reached"}, "tickvals": list(range(n)), "ticktext": [b[2] for b in BINS],
                  "thickness": 12, "len": 0.6}))
    n_groups = sum(1 for c in columns if c not in (SERVERS, UNGROUPED))
    if n_groups < len(columns):   # thin divider before the two context columns (not isolatable groups)
        fig.add_vline(x=n_groups - 0.5, line={"color": "#64748b", "width": 1, "dash": "dot"})
    style_figure(fig)
    fig.update_layout(
        title={"text": "Which machine groups did these accounts reach?"
                       "<br><sup>Columns: groups in order of first contact (size in brackets), then shared servers "
                       "and ungrouped hosts · rows: accounts in order of first contact</sup>"},
        xaxis={"title": "Machine group (guessed from which accounts work on which hosts)", "side": "bottom",
               "tickangle": -45, "showgrid": False},
        yaxis={"title": "Account the spread moved through", "autorange": "reversed", "showgrid": False},
        height=max(360, 120 + 22 * len(accounts)), margin={"l": 20, "r": 20, "t": 80, "b": 110})
    return fig, len(acc_tot) - len(accounts), len(col_tot) - len(keep_groups & set(col_tot.index))


def _evidence_text(ev: pd.DataFrame, n_groups_now: int) -> str | None:
    if ev.empty:
        return None
    stage = "1" if n_groups_now <= 1 else "2-3" if n_groups_now <= 3 else "4-10" if n_groups_now <= 10 else "> 10"
    parts = []
    for r in ev.itertuples(index=False):
        mark = "**" if str(r.groups_touched) == stage else ""
        parts.append(f"{mark}{r.groups_touched} touched: {r.hit_rate:.0%} vs {r.random:.0%} at random, "
                     f"~{r.median_hosts_in_touched_groups:.0f} hosts{mark}")
    return ("**Evidence from the red team (days 31-58 map):** on the same day, the attacker's next new target "
            "was inside the groups it had already touched — " + "; ".join(parts) + ". "
            f"This spread has touched **{n_groups_now}** group(s): "
            + ("isolating them is selective." if n_groups_now <= 10
               else "isolating all of them is barely better than random; start with the groups that have the most "
                    "reached hosts and new processes."))


def render_spread(root: str, seed: str | None, seed_time: int, horizon_s: int | None, key: str = "v6") -> None:
    if not seed:
        st.info("No seed host for this selection: the account made no remote logon in that hour.")
        return
    store = _store(root)
    sp = _spread(root, seed, int(seed_time), horizon_s)
    st.caption(f"Seed **{seed}**, spread from {clock(sp.t0)} (9 h look-back) · 2 hops, a reached host "
               "passes it on within 24 h · groups are a behavioural guess, not an asset inventory.")
    if sp.hosts.empty:
        st.info("The seed made no remote logon in this period, so the spread reached no host.")
        return
    sizes = store.group_summary.set_index("group_id")["n_hosts"].to_dict()
    gt = store.group_table(sp)
    n_groups = int(gt["is_group"].sum())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Hosts reached", f"{len(sp.hosts):,}")
    c2.metric("Accounts used", f"{len(sp.accounts):,}")
    c3.metric("Machine groups touched", n_groups)
    known = sp.hosts["new_proc"].dropna()
    c4.metric("Reached hosts with a new process", f"{int(known.astype(bool).sum())} of {len(known)} known",
              help="A process never seen on that host before started within 10 min after the logon that reached it. "
                   "Hosts without proc data that day, or still in their 3-day proc warm-up, are unknown "
                   "and not counted.")
    fig, hid_a, hid_g = build_figure(sp, sizes)
    st.plotly_chart(fig, width="stretch", key=f"{key}_fig")
    if hid_a or hid_g:
        st.caption(f"Showing the {MAX_ACCOUNTS} accounts and {MAX_GROUPS} groups with the most reached hosts; "
                   f"{hid_a} account(s) and {hid_g} group(s) are only in the tables below.")
    txt = _evidence_text(evidence(store.summary), n_groups)
    if txt:
        st.info(txt)

    st.subheader("Groups to isolate")
    show = gt.rename(columns={
        "column": "Group", "hosts_in_group": "Hosts in group", "hosts_reached": "Reached",
        "share_reached": "Share reached", "reached_new_process": "Reached, new process ≤10 min",
        "reached_with_proc_data": "Reached, proc known", "accounts": "Accounts",
        "first_reached": "First reached", "cumulative_hosts_to_isolate": "Hosts isolated, cumulative",
        "hosts": "Reached hosts"})
    st.dataframe(show.drop(columns=["is_group", "first_t"]), hide_index=True, width="stretch",
                 column_config={"Share reached": st.column_config.NumberColumn(format="percent")})
    st.caption("Ranked by hosts reached. Shared servers and ungrouped hosts are listed last: they are not one unit "
               "you can isolate together; decide host by host (the V4 process tab shows what started on each).")
    with st.expander("Table view of the matrix"):
        st.dataframe(sp.matrix.assign(first_reached=sp.matrix["first_t"].map(clock)).drop(columns=["first_t"]),
                     hide_index=True, width="stretch")


def _resolve(root: str, entity_type: str, entity_id: str, time_seconds: int) -> str | None:
    if entity_type == "host":
        return entity_id
    if entity_type == "user":
        return _store(root).seed_for_user(entity_id, int(time_seconds))
    raise ValueError("entity_type must be 'user' or 'host'")


def render_from_context(ctx, key: str = "v6_ctx") -> None:
    """From a V3 alert: InvestigationContext(entity_type, entity_id, time_seconds)."""
    root = _root_or_stop()
    if root is None:
        return
    seed = _resolve(root, ctx.entity_type, ctx.entity_id, int(ctx.time_seconds))
    horizon = st.selectbox("Spread horizon", list(HORIZONS), index=0, key=f"{key}_h")
    render_spread(root, seed, int(ctx.time_seconds), HORIZONS[horizon], key=key)


def _root_or_stop() -> str | None:
    root = data_root_from_env()
    if root is None:
        st.error("Set LANL_DATA to the data root (holding curated/tv6/b4 and curated/tv6/logon_proc).")
        return None
    missing = missing_inputs(root)
    if missing:
        st.error("Missing inputs: " + ", ".join(missing) + ". Run pipeline/run_logon_proc.py and analysis/machine_groups.py.")
        return None
    return str(root)


def render() -> None:
    st.header("V6 · Machine groups reached")
    st.markdown("**Who:** SOC analyst · **Question:** after an account is taken over, which groups of machines "
                "has the attacker reached? · **Decision:** isolate whole groups early, not only the hosts seen.")
    root = _root_or_stop()
    if root is None:
        return
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and st.toggle("Use the alert selected in V3", value=True, key="v6_use_ctx"):
        st.caption(f"From V3: {ctx.entity_type} **{ctx.entity_id}** at {clock(int(ctx.time_seconds))}")
        render_from_context(ctx)
        return
    c1, c2, c3, c4 = st.columns([2, 1, 1, 2])
    seed = c1.text_input("Seed host (suspected source)", value="C17693", key="v6_seed",
                         help="Default: the red team's main source host, as an example. In use, the seed comes "
                              "from the alert selected in V3.")
    day = c2.number_input("Relative day", 1, 58, value=2, key="v6_day")
    hour = c3.number_input("Hour", 0, 23, value=17, key="v6_hour")
    horizon = c4.selectbox("Spread horizon", list(HORIZONS), index=0, key="v6_h")
    seed_time = (int(day) - 1) * 86400 + int(hour) * 3600 + 1
    render_spread(root, seed.strip() or None, seed_time, HORIZONS[horizon], key="v6_manual")
