"""V3 · Alert queue (TV4 b4): suspicious accounts (Q2+Q5) and the hosts they logged on from, as known at the clock.

The analyst sets a budget (alerts/day). Each day's threshold X_d comes from the 7 previous days only
(analysis/alerting.py). An entity enters the queue at the END of its first hour with score >= X_d, and only
once the dashboard clock has reached that moment. The row shows that hour's score and reason.
The host tab lists a host in the first hour that an account logging on from it (primary_src_comp) crosses X_d, as the
SOC replay's host queue does (dashboard/soc_replay.py): any hour of the account, not only its own first alert, so
no host is listed without an alerted account.
Hands off to V4/V5 with InvestigationContext(entity_type, entity_id, time_seconds = first second of that hour).

With the SOC replay (docs/soc-loop.md), the budget is the session's: a change applies to alerts raised after the
clock, and each row follows the budget in force when it was raised. On Full scoring each row shows what the SOC
knows of it, and on duty the analyst decides it here: the verdict, and the accounts to reset and hosts to isolate,
the replay's suggestions or any other name seen in a logon.

Standalone run:
    streamlit run dashboard/views/alert_queue.py
"""
from __future__ import annotations

import inspect
import os
from pathlib import Path
import sys

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import causal_thresholds, first_alert_hour, hour_end_second, hour_first_second  # noqa: E402
from dashboard import clock  # noqa: E402
from dashboard import soc_replay as sr  # noqa: E402
from dashboard import soc_state as soc  # noqa: E402
from dashboard.investigation import InvestigationContext  # noqa: E402

BUDGET_KEY = "v3_budget"
WARMUP = "warm-up: the SOC starts on day 4"
NOT_RAISED = "not raised: the SOC blocked its logons"
# The Status column: a short name for what the SOC knows of a row, and how the row looks. What still waits for the
# analyst stands out; a decided alert is only ticked and greyed, so it does not draw the eye.
FADED = "color: #94a3b8"
STATUS = {
    soc.OPEN: ("Awaiting decision", "color: #b45309; font-weight: 600"),
    soc.INVESTIGATING: ("Investigating", ""),
    soc.MALICIOUS: ("✓ Malicious", None), soc.BENIGN: ("✓ Benign", None),  # None: the whole row is greyed
    WARMUP: ("Warm-up", "color: #64748b"), NOT_RAISED: ("Not raised", "color: #64748b"),
}
STATUS_CELL = {name: css for name, css in STATUS.values()}
ACTION_WORDS = {soc.ISOLATE_HOST: "isolate", soc.RESET_ACCOUNT: "reset"}
# The alert chosen in each table, by (entity, day). A table's own selection is a row number: Streamlit drops it while
# another view is shown, and it points at another alert once new alerts push the rows down. So V3 keeps the alert,
# and selects its row again on the way back or when the rows move.
PICKS_KEY = "v3_picks"
TABLES_KEY = "v3_tables"  # per table: the alerts of its rows in the last run, and the version of its widget key
RESTORED_KEY = "v3_restored"  # tables whose row was brought back without the table showing it (older Streamlit)
CAN_PRESELECT = "selection_default" in inspect.signature(st.dataframe).parameters  # Streamlit 1.58 and later
TAB_KEY = "v3_tab"  # the open tab, kept while another view is shown; another view may set it
TABS = ("Account alerts (Q2 + Q5)", "Source host alerts")

def _resolve_tv4_dir() -> Path | None:
    env_out = os.environ.get("LANL_OUT")
    if not env_out:
        return None
    p = Path(env_out) / "tv4"
    return p if p.is_dir() else None


def _read(tv4_dir: Path, name: str, post_review: bool = False) -> pd.DataFrame:
    """Post-review scores (b5 rules, down-weight only) once apply_exclusions.py has run, same as V7's main curve."""
    post = tv4_dir / f"{name}_post_review.parquet"
    p = post if post_review and post.is_file() else tv4_dir / f"{name}.parquet"
    return pd.read_parquet(p) if p.is_file() else pd.DataFrame()


@st.cache_data(show_spinner=False)
def queue(tv4_dir_str: str, score_col: str, budget: int) -> pd.DataFrame:
    """Every account alert of the data under this budget: the first crossing hour per account-day, with its alert time.

    Built from past-only thresholds, so it is the same whatever the clock; render() shows the rows already raised.
    """
    tv4_dir = Path(tv4_dir_str)
    key = "user_id"
    days = _read(tv4_dir, "alerts_user_day", post_review=True)
    hours = _read(tv4_dir, "alerts_user_hour", post_review=True)
    if days.empty or hours.empty:
        return pd.DataFrame()
    x = causal_thresholds(days[["day", score_col]], score_col, [budget])[budget]
    first = first_alert_hour(hours, key, score_col, x)
    q = first.rename(columns={"alert_hour": "hour_of_day"}).merge(hours, on=[key, "day", "hour_of_day"], how="left")
    q["threshold"] = q["day"].map(x)
    q["raised_at"] = hour_end_second(q["day"], q["hour_of_day"])
    q["time_seconds"] = hour_first_second(q["day"], q["hour_of_day"])
    # Day-level fields that use no later hour: review rule (past 7 days), labels (evaluation only).
    # Fan-out comes with the hour row: counted up to the end of the alert hour, for that hour's source host.
    day_cols = [c for c in ("review_rule", "is_redteam") if c in days.columns]
    q = q.merge(days[[key, "day", *day_cols]], on=[key, "day"], how="left")
    # New hosts so far today, up to the alert hour (hour table keeps every hour with a new host)
    so_far = hours[[key, "day", "hour_of_day", "n_new_user_dst"]].merge(first, on=[key, "day"])
    so_far = so_far[so_far["hour_of_day"] <= so_far["alert_hour"]].groupby([key, "day"])["n_new_user_dst"].sum()
    q = q.join(so_far.rename("n_new_so_far"), on=[key, "day"])
    roles = dict(zip(days["top_dst_comp"], days.get("dst_role", pd.Series("unknown", index=days.index))))
    q["dst_role"] = q["top_dst_comp"].map(roles).fillna("unknown")
    return q


@st.cache_data(show_spinner=False)
def crossings(tv4_dir_str: str, score_col: str, budget: int) -> pd.DataFrame:
    """Every account-hour at or above its day's threshold, with its source host: what the host tab groups."""
    tv4_dir = Path(tv4_dir_str)
    days = _read(tv4_dir, "alerts_user_day", post_review=True)
    hours = _read(tv4_dir, "alerts_user_hour", post_review=True)
    if days.empty or hours.empty:
        return pd.DataFrame()
    x = causal_thresholds(days[["day", score_col]], score_col, [budget])[budget]
    c = hours.loc[hours[score_col].to_numpy() >= hours["day"].map(x).to_numpy(),
                  ["user_id", "primary_src_comp", "day", "hour_of_day", "top_dst_comp", score_col]]
    c["threshold"] = c["day"].map(x)
    c["raised_at"] = hour_end_second(c["day"], c["hour_of_day"])
    c["time_seconds"] = hour_first_second(c["day"], c["hour_of_day"])
    if "is_redteam" in days.columns:
        c = c.merge(days[["user_id", "day", "is_redteam"]], on=["user_id", "day"], how="left")
    return c.reset_index(drop=True)


def on_schedule(build, sched) -> pd.DataFrame:
    """The rows of build(budget) for each budget of the session's schedule, each kept where its alert was raised
    under that budget: an alert raised at t follows the last change made before t, as in the SOC replay."""
    parts = []
    for b in sorted({b for _, b in sched}):
        q = build(b)
        if not q.empty:
            parts.append(q[sr.budget_at(sched, q["raised_at"].to_numpy()) == b])
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def action_text(actions: pd.DataFrame) -> pd.Series:
    """Per alert_id, the cut-offs its decision took, as 'isolate C1, C2; reset U1'."""
    if actions is None or actions.empty:
        return pd.Series(dtype=object)
    a = actions.sort_values(["kind", "target"])
    parts = a.groupby(["alert_id", "kind"], sort=False)["target"].agg(", ".join).reset_index()
    parts["text"] = parts["kind"].map(ACTION_WORDS) + " " + parts["target"]
    parts["order"] = parts["kind"].map({soc.ISOLATE_HOST: 0, soc.RESET_ACCOUNT: 1})
    return parts.sort_values("order").groupby("alert_id", sort=False)["text"].agg("; ".join)


def with_soc_status(q: pd.DataFrame, kind: str, entity_col: str, raised: pd.DataFrame,
                    first_day: int = sr.Policy().first_day, actions: pd.DataFrame | None = None) -> pd.DataFrame:
    """q with soc_status, what the SOC knows of each row's alert by now, soc_hour, the hour the replay raised it, and
    soc_actions, the cut-offs taken on it by now (from actions, the replay's actions by now).
    One alert per entity-day: after a cut-off the replay may raise a later hour of the day, or none."""
    cols = ["entity", "day", "hour", "status"] + (["alert_id"] if "alert_id" in raised.columns else [])
    a = raised.loc[raised["kind"] == kind, cols]
    a = a.rename(columns={"entity": entity_col, "hour": "soc_hour", "status": "soc_status"})
    q = q.drop(columns=["soc_hour", "soc_status", "alert_id", "soc_actions"], errors="ignore")
    q = q.merge(a, on=[entity_col, "day"], how="left")
    q["soc_status"] = q["soc_status"].fillna(NOT_RAISED).where(q["day"] >= first_day, WARMUP)
    done = action_text(actions)
    q["soc_actions"] = q["alert_id"].map(done).astype(object).fillna("") if "alert_id" in q.columns else ""
    return q


def _join(s: pd.Series) -> str:
    return ", ".join(dict.fromkeys(s.dropna().astype(str)))


def by_source_host(q: pd.DataFrame, score_col: str) -> pd.DataFrame:
    """Account alerts grouped by (day, host the account logged on from in its alert hour); the first alert opens the row."""
    q = q.dropna(subset=["primary_src_comp"]).sort_values(["raised_at", score_col], ascending=[True, False])
    agg = {
        "hour_of_day": ("hour_of_day", "first"), "raised_at": ("raised_at", "first"),
        "time_seconds": ("time_seconds", "first"), "score": (score_col, "max"), "threshold": ("threshold", "first"),
        "n_accounts": ("user_id", "nunique"), "accounts": ("user_id", _join), "targets": ("top_dst_comp", _join),
    }
    if "is_redteam" in q.columns:
        agg["is_redteam"] = ("is_redteam", "any")
    return q.groupby(["day", "primary_src_comp"], as_index=False, sort=False).agg(**agg)


def _format_fanout(row: pd.Series) -> str:
    """SMB/RPC fan-out of the source host from 00:00 to the end of the alert hour, so it uses no later flow."""
    cov = str(row.get("src_flow_coverage", "none"))
    if cov not in ("full", "partial") or pd.isna(row.get("src_fanout_smb_rpc")):
        return "N/A (no flows)"
    cnt = int(row["src_fanout_smb_rpc"])
    pct = row.get("src_fanout_rank_pct")
    if pd.isna(pct):
        return f"{cnt} hosts"
    return f"{cnt} hosts (rank {float(pct) * 100:.1f}%)"


def _set_context(entity_type: str, entity_id: str, time_seconds: int) -> None:
    ctx = InvestigationContext(
        entity_type=entity_type,
        entity_id=str(entity_id),
        time_seconds=max(1, int(time_seconds)),
    )
    st.session_state["investigation_context"] = ctx
    st.session_state["selected_entity_type"] = ctx.entity_type
    st.session_state["selected_entity_id"] = ctx.entity_id
    st.session_state["selected_time_seconds"] = ctx.time_seconds


def _selected_rows(key: str) -> list[int] | None:
    """The rows selected in the table as the browser sent them for this run, or None if the table was not on the
    page in the last run (the dashboard showed another view)."""
    if key not in st.session_state:
        return None
    state = st.session_state[key]
    try:
        return list(state["selection"]["rows"])
    except (KeyError, TypeError):
        return list(getattr(getattr(state, "selection", None), "rows", []) or [])


def row_style(row: pd.Series) -> list[str]:
    """A Styler row function for a table with a Status column (see STATUS)."""
    css = STATUS_CELL.get(row.get("Status"), "")
    if css is None:
        return [FADED] * len(row)
    return [css if col == "Status" else "" for col in row.index]


def _table(q: pd.DataFrame, columns: dict, key: str, show_rt: bool, rt_col: str, ident: tuple[str, str]):
    """The table, and its chosen row. ident names the columns of an alert's (entity, day): the chosen alert is kept
    by them, so the tick stays on it when the analyst comes back from another view or new alerts move the rows."""
    picks = st.session_state.setdefault(PICKS_KEY, {})
    restored = st.session_state.setdefault(RESTORED_KEY, set())
    tables = st.session_state.setdefault(TABLES_KEY, {})
    ids = [(str(e), int(d)) for e, d in zip(q[ident[0]], q[ident[1]])]
    before, version = tables.get(key, ((), 0))
    rows = _selected_rows(f"{key}_{version}")
    if rows is None:  # the table was not on the page in the last run: the alert kept
        chosen = picks.get(key)
    elif rows:  # the row ticked, in the rows the analyst saw
        chosen = before[rows[0]] if rows[0] < len(before) else None
    else:  # nothing ticked: cleared, or kept by a mark (older Streamlit)
        chosen = picks.get(key) if key in restored else None
    moved = rows is not None and tuple(ids) != tuple(before)
    if moved and chosen is not None:  # the rows moved under the tick: a new table, ticked on the same alert
        version += 1
    tables[key] = (tuple(ids), version)
    pos = ids.index(chosen) if chosen in ids else None
    again = pos is not None and (rows is None or moved)  # select the row from code
    mark = pos if not CAN_PRESELECT and pos is not None and (again or key in restored) else None
    display = pd.DataFrame({name: (f(q) if callable(f) else q[f]) for name, f in columns.items()})
    if mark is not None:  # older Streamlit cannot select a row from code: mark it instead
        display.insert(0, "Chosen", ["▶" if i == mark else "" for i in range(len(display))])
    if show_rt and rt_col in q.columns:
        display["Red team"] = q[rt_col].eq(True)
    data = display.style.format(precision=2)  # a Styler shows floats with 6 decimals otherwise
    if "Status" in display.columns:
        data = data.apply(row_style, axis=1)
    extra = {"selection_default": {"selection": {"rows": [pos]}}} if again and CAN_PRESELECT else {}
    # room for the cut-offs only once a row has some
    wide = ({"Actions": st.column_config.TextColumn(width="medium")}
            if "Actions" in display.columns and display["Actions"].astype(bool).any() else None)
    event = st.dataframe(data, width="stretch", hide_index=True, column_config=wide,
                         on_select="rerun", selection_mode="single-row", key=f"{key}_{version}", **extra)
    rows = list(event.selection.rows) if event and hasattr(event, "selection") else []
    if rows:
        picks[key] = ids[rows[0]]
        restored.discard(key)
        return q.iloc[rows[0]]
    if mark is not None:
        restored.add(key)
        return q.iloc[mark]
    restored.discard(key)
    if chosen is None:
        picks.pop(key, None)  # the analyst cleared the choice; an alert out of the rows for now stays kept
    return None


HANDOFF = (("V2", "Check activity"), ("V4", "Open profile"), ("V5", "Trace spread"), ("V6", "Explore groups"))
V2_KIND = {"user": "User", "host": "Destination host"}  # V2 counts a host's logons as their destination


def _check_activity(entity_type: str, entity_id: str, time_seconds: int) -> None:
    """V2 on the alerted account or host alone. Start day is the day V4 and V5 start from, 24 h before the alert
    hour, so the day before the alert is in the current window and the days before it are the history."""
    from dashboard.spread_data import start_of
    st.session_state["v2_kind"] = V2_KIND[entity_type]
    st.session_state[f"v2_entities_{entity_type}"] = [str(entity_id)]
    st.session_state["v2_start_day"] = (start_of(time_seconds) - 1) // clock.DAY + 1


def _open_investigation(entity_type: str, entity_id: str, time_seconds: int, target: str) -> None:
    """Follow the alert in another view: the view starts from it, and the dashboard opens it. A callback, so it runs
    before the menu is drawn again."""
    _set_context(entity_type, entity_id, time_seconds)
    if target == "V2":
        _check_activity(entity_type, entity_id, time_seconds)
    else:
        st.session_state[f"{target.lower()}_use_ctx"] = True
    if st.session_state.get(clock.SHELL_KEY):
        st.session_state["dashboard_view"] = target


def _handoff(entity_type: str, entity_id: str, sel: pd.Series, key: str) -> None:
    t = int(sel["time_seconds"])
    st.caption(f"Follow the alert on {entity_type} {entity_id} (day {int(sel['day'])}, hour {int(sel['hour_of_day'])})")
    with st.container(horizontal=True):
        for target, label in HANDOFF:
            st.button(f"{label} ({target})", key=f"{key}_{target.lower()}", on_click=_open_investigation,
                      args=(entity_type, entity_id, t, target))


def known_names(typed, names) -> tuple[list[str], list[str]]:
    """The typed names as the inventory spells them (case aside), and those it does not hold. Without an inventory
    (None) every name is taken as typed. No partial match: a cut-off must name exactly one account or host."""
    if names is None:
        return list(typed), []
    by_lower = {n.lower(): n for n in names}
    found = [by_lower.get(t.strip().lower()) for t in typed]
    return [f for f in found if f], [t for t, f in zip(typed, found) if not f]


def _budget_changed() -> None:
    """The analyst moved the budget: alerts raised after the clock follow it. Only on a move, since set_budget drops
    the budget changes and decisions made after the clock, and the clock may have been moved back since."""
    sr.set_budget(st.session_state, clock.now(), st.session_state[BUDGET_KEY])


def _decision(root: Path, sel: pd.Series, kind: str, entity: str, now: int, key: str) -> None:
    """What the SOC knows of the selected alert; on duty, the analyst decides it here."""
    status = sel.get("soc_status")
    if status == WARMUP:
        st.info("Warm-up (days 1–3): the SOC replay starts on day 4, so a decision on this alert would change nothing.")
        return
    if status == NOT_RAISED:
        st.info("The SOC replay has not raised this alert by now: the cut-offs in force blocked every logon of its "
                "hour. A later hour of the same day can still raise it.")
        return
    if status != soc.OPEN:
        st.caption(f"SOC: {status}.")
        return
    alert = {"kind": kind, "entity": entity, "day": int(sel["day"]), "hour": int(sel["soc_hour"])}
    if alert["hour"] != int(sel["hour_of_day"]):
        st.caption(f"The SOC replay raised this alert at the end of hour {alert['hour']}: the cut-offs blocked every "
                   "logon of the earlier hours.")
    suggested = sr.suggested_targets(root, alert)
    accounts = [t for k, t in suggested if k == soc.RESET_ACCOUNT]
    hosts = [t for k, t in suggested if k == soc.ISOLATE_HOST]
    form = f"{key}_{kind}_{entity}_{alert['day']}"
    with st.form(form):
        st.markdown(f"**Decide the alert on {kind} {entity}** (day {alert['day']}, hour {alert['hour']})")
        verdict = st.radio("Verdict", [soc.MALICIOUS, soc.BENIGN], horizontal=True, key=f"{form}_verdict")
        reset = st.multiselect("Accounts to reset", accounts, default=accounts, accept_new_options=True,
                               key=f"{form}_reset", help="Suggested: every account in the alert hour's logons. Type "
                                                         "any other account to add it.")
        isolate = st.multiselect("Hosts to isolate", hosts, default=hosts, accept_new_options=True,
                                 key=f"{form}_isolate", help="Suggested: every host the alert hour's logons came from. "
                                                             "Type any other host to add it, such as an attacker's "
                                                             "start host seen on an earlier day.")
        if not st.form_submit_button("Submit decision"):
            return
    targets = []
    if verdict == soc.MALICIOUS:
        from dashboard.views.spread_graph import _inventory  # the hosts and accounts seen in a logon by now, as V5
        for target_kind, typed, of in ((soc.RESET_ACCOUNT, reset, "user"), (soc.ISOLATE_HOST, isolate, "host")):
            names, unknown = known_names(typed, _inventory(str(root), of, now))
            if unknown:
                st.error(f"Not seen in any logon by {clock.moment(now)}: {', '.join(unknown)}. Check the names.")
                return
            targets += [(target_kind, n) for n in names]
    try:
        sr.decide(st.session_state, now, alert, verdict, targets)
    except ValueError as e:
        st.error(str(e))
        return
    st.rerun()


def render() -> None:
    if not clock.in_shell():
        st.header("V3 · Alert queue")
    now = clock.ensure()
    if not clock.in_shell():   # in the dashboard the bar shows the moment
        st.caption(f"As of {clock.moment(now)} · alerts raised up to now · "
                   "threshold per day from the 7 previous days (no future data)")

    tv4_dir = _resolve_tv4_dir()
    if tv4_dir is None:
        st.info("Set the `LANL_OUT` environment variable to the LANL Parquet folder containing `tv4/` outputs.")
        return

    c1, c2, c3, c4 = st.columns([2.0, 1.8, 1.7, 2.0])
    with c1:
        days_back = st.slider("Days shown (back from now)", 1, 58, 1, key="v3_days_back")
    with c2:
        score_mode = st.radio("Scoring mode", ["Full (all features)", "No-NTLM (bias control)"],
                              horizontal=True, key="v3_score_mode")
    with c3:
        # The session's budget at the clock: a move applies to alerts raised after it (soc_replay.set_budget).
        st.session_state[BUDGET_KEY] = sr.budget_now(st.session_state, now)
        st.select_slider("Alert budget / day", list(sr.BUDGETS), key=BUDGET_KEY, on_change=_budget_changed,
                         help="Sets each day's threshold X_d: the (budget x n)-th highest daily score over the n "
                              "previous days, so no future data (see V7). A change applies to alerts raised after "
                              "the clock; earlier ones keep the budget they were raised under, as in the SOC replay.")
    with c4:
        search = st.text_input("Filter user or host ID", "", key="v3_search").strip().lower()
    show_rt = st.checkbox("Show red team ground-truth column (evaluation only — hidden in SOC operations)",
                          value=False, key="v3_show_rt")

    use_no_ntlm = score_mode.startswith("No-NTLM")
    u_col = "score_no_ntlm" if use_no_ntlm else "score_full"
    today = (max(now, 1) - 1) // clock.DAY + 1

    def visible(q: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
        if q.empty:
            return q
        q = q[(q["raised_at"] <= now) & (q["day"] > today - days_back)]
        if search and cols:
            q = q[pd.concat([q[c].fillna("").astype(str).str.lower().str.contains(search) for c in cols], axis=1).any(axis=1)]
        return q.sort_values("raised_at", ascending=False).reset_index(drop=True)

    sched = sr.schedule(st.session_state)
    alerts = on_schedule(lambda b: queue(str(tv4_dir), u_col, b), sched)
    root = tv4_dir.parent
    raised = None  # the SOC's alerts by now; None without the replay, or on No-NTLM, which the SOC does not use
    actions = None
    if use_no_ntlm:
        st.caption("SOC status and decisions are on Full scoring only: the SOC replay raises its alerts on it.")
    elif sr.missing_inputs(root):
        st.caption(f"SOC status off: the SOC replay needs {', '.join(sr.missing_inputs(root))} (docs/soc-loop.md).")
    else:
        run = sr.current_run(root, st.session_state)
        raised, actions = soc.alerts_as_of(run, now), soc.actions_as_of(run, now)
    # first, so a decided alert shows without opening it
    soc_col = ({"Status": lambda d: d["soc_status"].map(lambda v: STATUS.get(v, (v,))[0]),
                "Actions": "soc_actions"} if raised is not None else {})

    tab_user, tab_host = st.tabs(list(TABS), key=TAB_KEY, on_change="rerun")  # tracked, so it is kept

    with tab_user:
        q = visible(alerts, ("user_id", "primary_src_comp", "top_dst_comp"))
        if raised is not None and not q.empty:
            q = with_soc_status(q, "account", "user_id", raised, actions=actions)
        if q.empty:
            st.info("No account alert raised by now in the chosen days.")
        else:
            sel = _table(q, {
                **soc_col,
                "Day": "day",
                "Alert hour": "hour_of_day",
                "Raised at": lambda d: d["raised_at"].map(clock.moment),
                "Account": "user_id",
                "Score": lambda d: d[u_col].round(2),
                "X (day)": lambda d: d["threshold"].round(2),
                "Source host": "primary_src_comp",
                "SMB/RPC fan-out (Q5)": lambda d: d.apply(_format_fanout, axis=1),
                "Target": "top_dst_comp",
                "Target role": "dst_role",
                "New hosts so far today": lambda d: d["n_new_so_far"].astype(int),
                "Reason (alert hour)": "reason_text",
                "Review rule (down-weighted)": lambda d: d.get("review_rule", pd.Series("", index=d.index)),
            }, "v3_user_table", show_rt, "is_redteam", ("user_id", "day"))
            if sel is not None:
                if raised is not None:
                    _decision(root, sel, "account", sel["user_id"], now, "v3_decide_user")
                _handoff("user", sel["user_id"], sel, "v3_investigate_user_btn")
        st.caption("SMB/RPC fan-out (Q5): distinct hosts the source host reached on port 135/139/445 from 00:00 to "
                   "the end of the alert hour, and its rank among all hosts at that hour. Router flows see only part "
                   "of the network: days 1–15 complete, 16–23 about 1/6 of the flows, none after day 23.")

    with tab_host:
        # Every crossing hour, cut at the clock before grouping, so a row lists only accounts alerted by now
        q = visible(on_schedule(lambda b: crossings(str(tv4_dir), u_col, b), sched), ())  # search below
        hosts = by_source_host(q, u_col) if not q.empty else q
        if raised is not None and not hosts.empty:
            hosts = with_soc_status(hosts, "host", "primary_src_comp", raised, actions=actions)
        if search and not hosts.empty:
            hosts = hosts[(hosts["primary_src_comp"] + " " + hosts["accounts"]).str.lower().str.contains(search)]
        if hosts.empty:
            st.info("No source host alert raised by now in the chosen days.")
        else:
            hosts = hosts.sort_values("raised_at", ascending=False).reset_index(drop=True)
            sel = _table(hosts, {
                **soc_col,
                "Day": "day",
                "Alert hour": "hour_of_day",
                "Raised at": lambda d: d["raised_at"].map(clock.moment),
                "Source host": "primary_src_comp",
                "Alerted accounts": "accounts",
                "Accounts": "n_accounts",
                "Top score": lambda d: d["score"].round(2),
                "X (day)": lambda d: d["threshold"].round(2),
                "Targets": "targets",
            }, "v3_host_table", show_rt, "is_redteam", ("primary_src_comp", "day"))
            if sel is not None:
                if raised is not None:
                    _decision(root, sel, "host", sel["primary_src_comp"], now, "v3_decide_host")
                _handoff("host", sel["primary_src_comp"], sel, "v3_investigate_host_btn")
        st.caption("One row per host and day: every account whose score crossed X_d in an hour it logged on from "
                   "the host, as the SOC replay's host queue. The row opens at the first of those hours.")



if __name__ == "__main__":
    st.set_page_config(page_title="V3 · Alert queue", layout="wide")
    render()
