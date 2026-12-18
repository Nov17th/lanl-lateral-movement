"""V3 · Alert queue (TV4 b4): account (Q2+Q5) and target-host (Q3) alerts with reasons, as known at the clock.

The analyst sets a budget (alerts/day). Each day's threshold X_d comes from the 7 previous days only
(analysis/alerting.py). An entity enters the queue at the END of its first hour with score >= X_d, and only
once the dashboard clock has reached that moment. The row shows that hour's score and reason.
Hands off to V4/V5 with InvestigationContext(entity_type, entity_id, time_seconds = first second of that hour).

Standalone run:
    streamlit run dashboard/views/alert_queue.py
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard.ui import view_header

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import causal_thresholds, first_alert_hour, hour_end_second, hour_first_second  # noqa: E402
from dashboard import clock  # noqa: E402
from dashboard.investigation import InvestigationContext  # noqa: E402
from dashboard.style import BLUE, AMBER, style_figure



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
def queue(tv4_dir_str: str, kind: str, score_col: str, budget: int) -> pd.DataFrame:
    """Every alert of the data under this budget: the first crossing hour per entity-day, with its alert time.

    Built from past-only thresholds, so it is the same whatever the clock; render() shows the rows already raised.
    """
    tv4_dir = Path(tv4_dir_str)
    user = kind == "user"
    key = "user_id" if user else "dst_comp"
    days = _read(tv4_dir, "alerts_user_day" if user else "alerts_host_day", post_review=user)
    hours = _read(tv4_dir, "alerts_user_hour" if user else "alerts_host_hour", post_review=user)
    if days.empty or hours.empty:
        return pd.DataFrame()
    x = causal_thresholds(days[["day", score_col]], score_col, [budget])[budget]
    first = first_alert_hour(hours, key, score_col, x)
    q = first.rename(columns={"alert_hour": "hour_of_day"}).merge(hours, on=[key, "day", "hour_of_day"], how="left")
    q["threshold"] = q["day"].map(x)
    q["raised_at"] = hour_end_second(q["day"], q["hour_of_day"])
    q["time_seconds"] = hour_first_second(q["day"], q["hour_of_day"])
    # Day-level fields that use no later hour: review rule (past 7 days), labels (evaluation only), flow fan-out
    day_cols = [c for c in ("review_rule", "is_redteam", "is_redteam_target", "src_fanout_smb_rpc",
                            "src_fanout_rank_pct", "src_flow_coverage") if c in days.columns]
    q = q.merge(days[[key, "day", *day_cols]], on=[key, "day"], how="left")
    # Older hour exports lack reasons. A day-level reason may describe a later
    # peak hour, so it cannot stand in for the reason at this alert's hour.
    if "reason_text" not in q.columns:
        q["reason_text"] = "Unavailable in this hourly export"
    if user:
        # New hosts so far today, up to the alert hour (hour table keeps every hour with a new host)
        so_far = hours[[key, "day", "hour_of_day", "n_new_user_dst"]].merge(first, on=[key, "day"])
        so_far = so_far[so_far["hour_of_day"] <= so_far["alert_hour"]].groupby([key, "day"])["n_new_user_dst"].sum()
        q = q.join(so_far.rename("n_new_so_far"), on=[key, "day"])
        roles = dict(zip(days["top_dst_comp"], days.get("dst_role", pd.Series("unknown", index=days.index))))
        q["dst_role"] = q["top_dst_comp"].map(roles).fillna("unknown")
    else:
        roles = dict(zip(days["dst_comp"], days.get("host_role", pd.Series("unknown", index=days.index))))
        q["host_role"] = q["dst_comp"].map(roles).fillna("unknown")
    return q


def _format_fanout(row: pd.Series, now: int) -> str:
    """TV3's fan-out is a whole-day count, so it is shown only once the day is over."""
    if now < int(row["day"]) * clock.DAY:
        return "day not over"
    cov = str(row.get("src_flow_coverage", "none"))
    if cov not in ("full", "partial") or pd.isna(row.get("src_fanout_smb_rpc")):
        return "N/A (no flows)"
    cnt = int(row["src_fanout_smb_rpc"])
    pct = row.get("src_fanout_rank_pct")
    if pd.isna(pct):
        return f"{cnt} hosts"
    return f"{float(pct) * 100:.1f}% ({cnt} hosts)"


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


def _open_investigation(entity_type: str, entity_id: str, time_seconds: int, target: str) -> None:
    """A callback runs before the shell draws its navigation widget again."""
    _set_context(entity_type, entity_id, time_seconds)
    st.session_state[f"{target.lower()}_use_ctx"] = True
    if st.session_state.get(clock.SHELL_KEY):
        st.session_state["dashboard_view"] = target


def _table(q: pd.DataFrame, columns: dict, key: str, show_rt: bool, rt_col: str):
    display = pd.DataFrame({name: (f(q) if callable(f) else q[f]) for name, f in columns.items()})
    if show_rt and rt_col in q.columns:
        display["Red team"] = q[rt_col].eq(True)
    event = st.dataframe(display, use_container_width=True, hide_index=True,
                         on_select="rerun", selection_mode="single-row", key=key)
    rows = event.selection.rows if event and hasattr(event, "selection") else []
    return q.iloc[rows[0]] if rows else None


def _handoff(entity_type: str, entity_id: str, sel: pd.Series, key: str) -> None:
    t = int(sel["time_seconds"])
    st.caption(f"Investigate {entity_type} {entity_id} · day {int(sel['day'])}, hour {int(sel['hour_of_day'])}")
    with st.container(horizontal=True):
        for target, label in (("V4", "Open profile"), ("V5", "Trace spread"), ("V6", "Explore groups")):
            st.button(label, key=f"{key}_{target.lower()}", on_click=_open_investigation,
                      args=(entity_type, entity_id, t, target))
    if not st.session_state.get(clock.SHELL_KEY):
        st.caption("Open the dashboard shell to navigate between investigation views.")


def render() -> None:
    view_header("V3")
    now = clock.ensure()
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
        budget = st.select_slider("Alert budget / day", [5, 10, 15, 20, 25, 50, 100], 20, key="v3_budget",
                                  help="Sets each day's threshold X_d: the (budget x n)-th highest daily score "
                                       "over the n previous days (see V7).")
    with c4:
        search = st.text_input("Filter user or host ID", "", key="v3_search").strip().lower()
    show_rt = st.checkbox("Show red team ground-truth column (evaluation only — hidden in SOC operations)",
                          value=False, key="v3_show_rt")

    use_no_ntlm = score_mode.startswith("No-NTLM")
    u_col = "score_no_ntlm" if use_no_ntlm else "score_full"
    h_col = "score_host_q3_no_ntlm" if use_no_ntlm else "score_host_q3"
    today = (max(now, 1) - 1) // clock.DAY + 1

    def visible(q: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
        if q.empty:
            return q
        q = q[(q["raised_at"] <= now) & (q["day"] > today - days_back)]
        if search:
            q = q[pd.concat([q[c].fillna("").astype(str).str.lower().str.contains(search) for c in cols], axis=1).any(axis=1)]
        return q.sort_values("raised_at", ascending=False).reset_index(drop=True)

    user_queue = visible(queue(str(tv4_dir), "user", u_col, budget), ("user_id", "primary_src_comp", "top_dst_comp"))
    host_queue = visible(queue(str(tv4_dir), "host", h_col, budget), ("dst_comp", "sample_new_user"))
    counts = st.columns(3)
    counts[0].metric("Account alerts", len(user_queue))
    counts[1].metric("Target host alerts", len(host_queue))
    counts[2].metric("Budget / day / queue", budget)
    with st.expander("Alert arrival pattern", expanded=True):
        fig = go.Figure()
        for name, frame, color in (("Accounts", user_queue, BLUE), ("Target hosts", host_queue, AMBER)):
            if not frame.empty:
                arrivals = frame.groupby("raised_at").size()
                fig.add_bar(x=arrivals.index / clock.DAY + 1, y=arrivals, name=name, marker_color=color)
        style_figure(fig)
        fig.update_layout(height=230, barmode="stack", margin=dict(l=10, r=10, t=10, b=35),
                          xaxis_title="Relative day · alert raised", yaxis_title="Alerts", legend=dict(y=1.15))
        st.plotly_chart(fig, width="stretch", theme=None)
    tab_user, tab_host = st.tabs(["Account alerts (Q2 + Q5)", "Target host alerts (Q3)"])

    with tab_user:
        q = user_queue
        if q.empty:
            st.info("No account alert raised by now in the chosen days.")
        else:
            sel = _table(q, {
                "Day": "day",
                "Alert hour": "hour_of_day",
                "Raised at": lambda d: d["raised_at"].map(clock.moment),
                "Account": "user_id",
                "Score": lambda d: d[u_col].round(2),
                "X (day)": lambda d: d["threshold"].round(2),
                "Source host": "primary_src_comp",
                "SMB/RPC fan-out (Q5)": lambda d: d.apply(_format_fanout, axis=1, now=now),
                "Target": "top_dst_comp",
                "Target role": "dst_role",
                "New hosts so far today": lambda d: d["n_new_so_far"].astype(int),
                "Reason (alert hour)": "reason_text",
                "Review rule (down-weighted)": lambda d: d.get("review_rule", pd.Series("", index=d.index)),
            }, "v3_user_table", show_rt, "is_redteam")
            if sel is not None:
                _handoff("user", sel["user_id"], sel, "v3_investigate_user_btn")
        st.caption("SMB/RPC fan-out (Q5) is TV3's whole-day count from router flows: shown once the day is over, "
                   "and only on days 1–23 (complete on 1–15, partial on 16–23).")

    with tab_host:
        q = host_queue
        if q.empty:
            st.info("No target host alert raised by now in the chosen days.")
        else:
            sel = _table(q, {
                "Day": "day",
                "Alert hour": "hour_of_day",
                "Raised at": lambda d: d["raised_at"].map(clock.moment),
                "Target host": "dst_comp",
                "Host role": "host_role",
                "Q3 score": lambda d: d[h_col].round(2),
                "X (day)": lambda d: d["threshold"].round(2),
                "New users (hour)": lambda d: d["n_new_users_to_host"].astype(int),
                "New user %": lambda d: (d["new_user_ratio"] * 100.0).round(1),
                "Prior users": lambda d: d["prev_users_on_host"].astype(int),
                "Sample new user": lambda d: d["sample_new_user"].fillna(""),
                "Reason (alert hour)": "reason_text",
            }, "v3_host_table", show_rt, "is_redteam_target")
            if sel is not None:
                _handoff("host", sel["dst_comp"], sel, "v3_investigate_host_btn")

    if "investigation_context" in st.session_state:
        ctx = st.session_state["investigation_context"]
        st.caption(f"Selected alert: {ctx.entity_type} {ctx.entity_id} · flagged hour starts at "
                   f"{clock.moment(ctx.time_seconds)}")


if __name__ == "__main__":
    st.set_page_config(page_title="V3 · Alert queue", layout="wide")
    render()
