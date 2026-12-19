"""V3 · Alert queue (TV4 b4): suspicious accounts (Q2+Q5) and the hosts they logged on from, as known at the clock.

The analyst sets a budget (alerts/day). Each day's threshold X_d comes from the 7 previous days only
(analysis/alerting.py). An entity enters the queue at the END of its first hour with score >= X_d, and only
once the dashboard clock has reached that moment. The row shows that hour's score and reason.
The host tab is the same alerts grouped by the host the account logged on from in its alert hour
(primary_src_comp): every alerted account's host is listed, and no host is listed without an alerted account.
Hands off to V4/V5 with InvestigationContext(entity_type, entity_id, time_seconds = first second of that hour).

Standalone run:
    streamlit run dashboard/views/alert_queue.py
"""
from __future__ import annotations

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
from dashboard.investigation import InvestigationContext  # noqa: E402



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
    if st.button(f"Investigate {entity_type} {entity_id} (day {int(sel['day'])}, hour {int(sel['hour_of_day'])}) "
                 "in V4 / V5", key=key):
        _set_context(entity_type, entity_id, t)
        st.success(f"InvestigationContext set: {entity_type}={entity_id}, first second of the alert hour={t}. "
                   "Switch to V4 or V5 in the sidebar.")


def render() -> None:
    st.header("V3 · Alert queue")
    now = clock.ensure()
    st.caption(f"As of {clock.moment(now)} · alerts raised up to now · "
               "threshold per day from the 7 previous days (no future data)")
    st.markdown(
        "**User:** SOC analyst  ·  **Question:** Which account (Q2), or the host it logged on from, should be triaged first, "
        "and is its source host scanning over SMB/RPC (Q5)?  ·  "
        "**Decision:** Prioritize an alert for V4/V5 investigation or dismiss."
    )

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
    today = (max(now, 1) - 1) // clock.DAY + 1

    def visible(q: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
        if q.empty:
            return q
        q = q[(q["raised_at"] <= now) & (q["day"] > today - days_back)]
        if search and cols:
            q = q[pd.concat([q[c].fillna("").astype(str).str.lower().str.contains(search) for c in cols], axis=1).any(axis=1)]
        return q.sort_values("raised_at", ascending=False).reset_index(drop=True)

    tab_user, tab_host = st.tabs(["Account alerts (Q2 + Q5)", "Source host alerts"])
    alerts = queue(str(tv4_dir), u_col, budget)

    with tab_user:
        q = visible(alerts, ("user_id", "primary_src_comp", "top_dst_comp"))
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
                "SMB/RPC fan-out (Q5)": lambda d: d.apply(_format_fanout, axis=1),
                "Target": "top_dst_comp",
                "Target role": "dst_role",
                "New hosts so far today": lambda d: d["n_new_so_far"].astype(int),
                "Reason (alert hour)": "reason_text",
                "Review rule (down-weighted)": lambda d: d.get("review_rule", pd.Series("", index=d.index)),
            }, "v3_user_table", show_rt, "is_redteam")
            if sel is not None:
                _handoff("user", sel["user_id"], sel, "v3_investigate_user_btn")
        st.caption("SMB/RPC fan-out (Q5): distinct hosts the source host reached on port 135/139/445 from 00:00 to "
                   "the end of the alert hour, and its rank among all hosts at that hour. Router flows see only part "
                   "of the network: days 1–15 complete, 16–23 about 1/6 of the flows, none after day 23.")

    with tab_host:
        q = visible(alerts, ())  # search below, on the grouped rows
        hosts = by_source_host(q, u_col) if not q.empty else q
        if search and not hosts.empty:
            hosts = hosts[(hosts["primary_src_comp"] + " " + hosts["accounts"]).str.lower().str.contains(search)]
        if hosts.empty:
            st.info("No source host alert raised by now in the chosen days.")
        else:
            hosts = hosts.sort_values("raised_at", ascending=False).reset_index(drop=True)
            sel = _table(hosts, {
                "Day": "day",
                "Alert hour": "hour_of_day",
                "Raised at": lambda d: d["raised_at"].map(clock.moment),
                "Source host": "primary_src_comp",
                "Alerted accounts": "accounts",
                "Accounts": "n_accounts",
                "Top score": lambda d: d["score"].round(2),
                "X (day)": lambda d: d["threshold"].round(2),
                "Targets": "targets",
            }, "v3_host_table", show_rt, "is_redteam")
            if sel is not None:
                _handoff("host", sel["primary_src_comp"], sel, "v3_investigate_host_btn")
        st.caption("One row per host and day: the accounts alerted in the other tab, grouped by the host each "
                   "logged on from in its alert hour. The row opens at the first of those alerts.")

    if "investigation_context" in st.session_state:
        ctx = st.session_state["investigation_context"]
        st.sidebar.caption(f"Active V3 handoff: {ctx.entity_type} {ctx.entity_id} @ t={ctx.time_seconds}s")


if __name__ == "__main__":
    st.set_page_config(page_title="V3 · Alert queue", layout="wide")
    render()
