"""Overview: where the shift stands at the clock, on one screen, before any view is opened.

Four questions, each answered from a view's own source and opening that view: is the network busier than before
(V1's hourly logons), which alerts wait for a decision (V3's queues, with the session's budget and SOC replay), what
is cut off now (the replay's actions in force) and how complete today's data is (V8). Nothing here is new analysis,
and nothing reads the red team's labels.

Standalone run:
    streamlit run dashboard/views/overview.py
"""
from __future__ import annotations

from pathlib import Path
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import hour_first_second  # noqa: E402
from dashboard import clock, tv2_data  # noqa: E402
from dashboard import soc_replay as sr  # noqa: E402
from dashboard import soc_state as soc  # noqa: E402
from dashboard.quality_data import QUALITY_DIR  # noqa: E402
from dashboard.style import style_figure  # noqa: E402
from dashboard.views import alert_queue as v3  # noqa: E402
from dashboard.views import network_rhythm as v1  # noqa: E402

METRIC = "auth_logons"  # V1's default: successful human logons per hour
SOURCES = ("auth", "flows", "proc", "dns")  # V8's collected sources, in the order the tile lists them
KIND_WORD = {"account": "Account", "host": "Host"}
TABLE_OF = {"account": ("v3_user_table", "Account alerts (Q2 + Q5)"), "host": ("v3_host_table", "Source host alerts")}


def _open(view: str) -> None:
    st.session_state["dashboard_view"] = view


def _open_button(view: str, label: str, key: str) -> None:
    st.button(label, key=key, on_click=_open, args=(view,), icon=":material/arrow_forward:")


def _network(now: int):
    """V1's hourly logons with their weekly reference, the hours ended by now, and the same hour one day before."""
    try:
        data = tv2_data.load("network_hourly.parquet")
    except FileNotFoundError:
        return None
    ref = v1.weekly_reference_data(data.sort_values("hour_bin"), METRIC)
    done = v1.completed_hours(ref, now)
    if done.empty:
        return done
    done = done.set_index("hour_bin", drop=False)
    done["day_before"] = done["hour_bin"].sub(24).map(done[METRIC])
    return done.reset_index(drop=True)


def _network_tile(net) -> None:
    if net is None:
        st.metric("Human logons, last hour", "Unknown")
        st.caption("V1's data package is missing.")
        return
    if net.empty:
        st.metric("Human logons, last hour", "None yet")
        st.caption("The first hour ends at day 1 01:00.")
        return
    last = net.iloc[-1]
    median = last[f"{METRIC}_median"]
    # V1's reference once it exists (day 8 on); before that, the day before
    base, word = (median, "past median") if pd.notna(median) and median else (last["day_before"], "day before")
    delta = f"{(last[METRIC] - base) / base:+.0%} vs {word}" if pd.notna(base) and base else None
    st.metric(f"Human logons, {int(last['hour']):02d}:00 to {int(last['hour']) + 1:02d}:00",
              f"{last[METRIC]:,.0f}", delta=delta, delta_color="off",
              help=f"Day {int(last['day'])}: the last hour ended by the clock. From day 8 against the median of the "
                   "same hour in past weeks, as V1; before that against the same hour a day before.")
    if pd.notna(last[f"{METRIC}_upper"]):
        above = v1.above_reference(net.tail(1), METRIC).iloc[0]
        st.caption(f"Past weeks at this hour reach {last[f'{METRIC}_upper']:,.0f}: "
                   + ("above that range." if above else "within range."))
    else:
        st.caption("The weekly reference starts on day 8 (V1).")


def _day_ticks(lo: int, hi: int) -> tuple[list[float], list[str]]:
    """Ticks every 6 hours from day lo to the end of day hi, on x = relative day (day N 00:00 is N)."""
    vals = [lo + k / 4 for k in range((hi - lo + 1) * 4)]
    return vals, [f"Day {int(v)}" if v == int(v) else f"{round(v % 1 * 24):02d}:00" for v in vals]


def _network_chart(net, now: int) -> None:
    """Yesterday and today, drawn as V1 draws them: the past weeks' median and variation once they exist (day 8 on),
    and before that the same hours a day before."""
    today = (max(now, 1) - 1) // clock.DAY + 1
    lo = max(1, today - 1)
    window = net[net["hour_bin"] >= (lo - 1) * 24]
    x = window["hour_bin"] / 24 + 1
    median, lower, upper = (window[f"{METRIC}_{k}"] for k in ("median", "lower", "upper"))
    fig = go.Figure()
    valid = lower.notna() & upper.notna()
    for n, (_, block) in enumerate(window[valid].groupby(valid.ne(valid.shift()).cumsum()[valid])):
        bx = block["hour_bin"] / 24 + 1  # one polygon per run of hours with a reference, as V1, so none bridges a gap
        fig.add_trace(go.Scatter(x=bx, y=block[f"{METRIC}_lower"], mode="lines", line={"width": 0},
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=bx, y=block[f"{METRIC}_upper"], mode="lines", line={"width": 0}, fill="tonexty",
                                 fillcolor="rgba(15,118,110,0.16)", name="Past variation", legendgroup="ref",
                                 showlegend=n == 0, hoverinfo="skip"))
    if median.notna().any():
        fig.add_trace(go.Scatter(x=x, y=median, mode="lines", name="Past median",
                                 line={"color": "#0f766e", "dash": "dash", "width": 2},
                                 hovertemplate="Past median: %{y:,.0f}<extra></extra>"))
    before = window["day_before"].where(median.isna())  # only where V1 has no weekly reference yet
    if before.notna().any():
        fig.add_trace(go.Scatter(x=x, y=before, mode="lines", name="Day before",
                                 line={"color": "#94a3b8", "dash": "dot", "width": 1.5},
                                 hovertemplate="Day before: %{y:,.0f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=window[METRIC], mode="lines", name="Observed",
                             line={"color": "#2563eb", "width": 2.5},
                             customdata=window[["day", "hour"]],
                             hovertemplate="Day %{customdata[0]}, %{customdata[1]:02d}:00<br>%{y:,.0f}<extra></extra>"))
    style_figure(fig)
    vals, text = _day_ticks(lo, today)
    fig.update_xaxes(range=[lo, today + 1], tickvals=vals, ticktext=text)
    fig.update_layout(height=260, margin={"l": 10, "r": 10, "t": 10, "b": 10},
                      yaxis_title="Logons per hour", legend={"orientation": "h", "y": 1.12, "x": 0})
    st.plotly_chart(fig, width="stretch", theme=None, key="ov_network",
                    alt="Human logons per hour, yesterday and today up to the clock, with V1's weekly reference from "
                        "day 8 and the same hours a day before until then.")


def _warmup_alerts(tv4: Path, now: int, today: int) -> pd.DataFrame:
    """Days 1 to 3: the SOC raises nothing yet, so the alerts are V3's own rows of today, for review only."""
    sched = sr.schedule(st.session_state)
    acc = v3.on_schedule(lambda b: v3.queue(str(tv4), "score_full", b), sched)
    hosts = v3.on_schedule(lambda b: v3.crossings(str(tv4), "score_full", b), sched)
    parts = []
    if not acc.empty:
        a = acc[(acc["raised_at"] <= now) & (acc["day"] == today)]
        parts.append(pd.DataFrame({"kind": "account", "entity": a["user_id"], "day": a["day"],
                                   "hour": a["hour_of_day"], "raised_at": a["raised_at"]}))
    if not hosts.empty:
        h = hosts[(hosts["raised_at"] <= now) & (hosts["day"] == today)]
        h = v3.by_source_host(h, "score_full") if not h.empty else h
        if not h.empty:
            parts.append(pd.DataFrame({"kind": "host", "entity": h["primary_src_comp"], "day": h["day"],
                                       "hour": h["hour_of_day"], "raised_at": h["raised_at"]}))
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["kind", "entity", "day", "hour",
                                                                                   "raised_at"])
    return out.assign(status=v3.WARMUP, actions="")


def _soc_alerts(run, now: int, today: int) -> pd.DataFrame:
    """The SOC's alerts of today, and any earlier one still waiting, with the cut-offs each decision took."""
    a = soc.alerts_as_of(run, now)
    waiting = a["status"].isin([soc.OPEN, soc.INVESTIGATING])
    a = a[(a["day"] == today) | waiting].copy()
    a["actions"] = a["alert_id"].map(v3.action_text(soc.actions_as_of(run, now))).astype(object).fillna("")
    return a[["kind", "entity", "day", "hour", "raised_at", "status", "actions"]]


def _decide_in_v3(kind: str, entity: str, day: int, today: int) -> None:
    """V3 opens with this alert chosen, in its tab, with enough days shown to hold it."""
    table, tab = TABLE_OF[kind]
    st.session_state.setdefault(v3.PICKS_KEY, {})[table] = (str(entity), int(day))
    st.session_state.setdefault(v3.RESTORED_KEY, set()).discard(table)
    st.session_state.pop(table, None)
    st.session_state["v3_days_back"] = max(int(st.session_state.get("v3_days_back", 1)), today - int(day) + 1)
    st.session_state["v3_search"] = ""
    st.session_state[v3.OPEN_TAB_KEY] = tab
    st.session_state["dashboard_view"] = "V3"


def _alerts_tile(alerts: pd.DataFrame | None, warmup: bool, auto: bool, today: int) -> None:
    if alerts is None:
        st.metric("Alerts", "Unknown")
        st.caption("The alert queues (tv4/) are missing.")
        return
    if warmup:
        st.metric("Alerts today, warm-up", f"{len(alerts)}")
        st.caption("The SOC starts on day 4: review only, nothing to decide.")
        return
    waiting = alerts["status"].isin([soc.OPEN, soc.INVESTIGATING])
    earlier = int((waiting & (alerts["day"] < today)).sum())
    st.metric("Alerts under investigation" if auto else "Alerts awaiting decision", f"{int(waiting.sum()):,}")
    decided = int(alerts["status"].isin([soc.MALICIOUS, soc.BENIGN]).sum())
    st.caption((f"{earlier:,} of them from earlier days. " if earlier else "")
               + f"{decided} decided today" + (" by the automatic team." if auto else "."))


def _cutoffs(run, now: int) -> pd.DataFrame:
    a = soc.actions_as_of(run, now)
    return a[a["state"] == soc.IN_FORCE].sort_values(["kind", "target"])


def _cutoffs_tile(cut: pd.DataFrame | None) -> None:
    if cut is None:
        st.metric("Cut-offs in force", "Unknown")
        st.caption("The SOC replay's inputs are missing.")
        return
    hosts = int((cut["kind"] == soc.ISOLATE_HOST).sum())
    accounts = int((cut["kind"] == soc.RESET_ACCOUNT).sum())
    st.metric("Cut-offs in force", f"{hosts + accounts}")
    st.caption(f"{hosts} host{'s' * (hosts != 1)} isolated, {accounts} account{'s' * (accounts != 1)} reset.")


@st.cache_data(show_spinner=False)
def _rows_by_day(path: str, modified: float) -> pd.DataFrame:
    return pd.read_csv(path)


def _data_tile(today: int) -> None:
    path = QUALITY_DIR / "rows_by_day.csv"
    if not path.is_file():
        st.metric(f"Data on day {today}", "Unknown")
        st.caption("V8's quality tables are missing.")
        return
    rows = _rows_by_day(str(path), path.stat().st_mtime)
    day = rows[(rows["day"] == today) & rows["source"].isin(SOURCES)].set_index("source")["coverage"]
    full = [s for s in SOURCES if day.get(s) == "full"]
    st.metric(f"Data on day {today}", f"{len(full)} of {len(SOURCES)} full")
    st.caption("; ".join(f"{s} {day.get(s, 'none')}" for s in SOURCES) + " (V8).")


def _alert_list(alerts: pd.DataFrame, today: int) -> None:
    if alerts.empty:
        st.caption("No alert raised today.")
        return
    alerts = alerts.sort_values("raised_at", ascending=False).reset_index(drop=True)
    shown = pd.DataFrame({
        "Status": alerts["status"].map(lambda v: v3.STATUS.get(v, (v,))[0]),
        "Alert": alerts["kind"].map(KIND_WORD) + " " + alerts["entity"].astype(str),
        "Hour": [f"day {d} {h:02d}:00" for d, h in zip(alerts["day"], alerts["hour"])],
        "Actions": alerts["actions"],
    })
    if not shown["Actions"].astype(bool).any():
        shown = shown.drop(columns="Actions")
    event = st.dataframe(shown.style.apply(v3.row_style, axis=1), hide_index=True, width="stretch",
                         column_config={"Status": st.column_config.TextColumn(width="medium")},
                         on_select="rerun", selection_mode="single-row", key="ov_alerts",
                         height=min(36 + 35 * len(shown), 246))
    rows = list(event.selection.rows) if event and hasattr(event, "selection") else []
    if not rows:
        st.caption("Choose an alert to decide it in V3 or follow it in another view.")
        return
    sel = alerts.iloc[rows[0]]
    kind, entity, day, hour = sel["kind"], str(sel["entity"]), int(sel["day"]), int(sel["hour"])
    entity_type = "user" if kind == "account" else "host"
    start = int(hour_first_second(pd.Series([day]), pd.Series([hour])).iloc[0])
    with st.container(horizontal=True):
        st.button("Decide in V3" if sel["status"] == soc.OPEN else "Open in V3", key="ov_to_v3",
                  type="primary", on_click=_decide_in_v3, args=(kind, entity, day, today))
        for target, label in v3.HANDOFF:
            st.button(f"{label} ({target})", key=f"ov_to_{target.lower()}", on_click=v3._open_investigation,
                      args=(entity_type, entity, start, target))


def render() -> None:
    if not clock.in_shell():
        st.header("Overview")
    now = clock.ensure()
    today = (max(now, 1) - 1) // clock.DAY + 1
    tv4 = v3._resolve_tv4_dir()
    root = tv4.parent if tv4 is not None else None
    run = None
    if root is not None and not sr.missing_inputs(root):
        run = sr.current_run(root, st.session_state)
    warmup = today < sr.Policy().first_day
    auto = sr.mode(st.session_state) == soc.AUTO
    if tv4 is None:
        alerts = None
    elif warmup:
        alerts = _warmup_alerts(tv4, now, today)
    elif run is not None:
        alerts = _soc_alerts(run, now, today)
    else:
        alerts = None
    cut = _cutoffs(run, now) if run is not None else None
    net = _network(now)

    tiles = st.columns(4, gap="medium")
    for col, draw in zip(tiles, (lambda: _network_tile(net), lambda: _alerts_tile(alerts, warmup, auto, today),
                                 lambda: _cutoffs_tile(cut), lambda: _data_tile(today))):
        with col.container(border=True):
            draw()

    left, right = st.columns([1.1, 1], gap="medium")
    with left.container(border=True):
        st.markdown("**Network: human logons per hour, yesterday and today**")
        if net is not None and not net.empty:
            _network_chart(net, now)
        else:
            st.caption("No hour has ended yet." if net is not None else "V1's data package is missing.")
        _open_button("V1", "Open V1 Rhythm", "ov_open_v1")
    with right.container(border=True):
        st.markdown("**Alerts of today" + (" (warm-up, review only)**" if warmup else
                                           " and any still waiting**"))
        if alerts is None:
            st.caption("The alert queues or the SOC replay's inputs are missing.")
        else:
            _alert_list(alerts, today)
        if cut is not None and not cut.empty:
            st.markdown("**Cut-offs in force**")
            words = {soc.ISOLATE_HOST: "Isolated", soc.RESET_ACCOUNT: "Reset"}
            st.caption(" ".join(f"{words[k]} until {clock.moment(e)}: {', '.join(g['target'])}."
                                for (k, e), g in cut.groupby(["kind", "end_at"], sort=False)))
        _open_button("V3", "Open V3 Alerts", "ov_open_v3")


if __name__ == "__main__":
    st.set_page_config(page_title="Overview", layout="wide")
    render()
