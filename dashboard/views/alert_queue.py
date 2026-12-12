"""V3 · Alert queue (TV4 b4): ranked account (Q2+Q5) and target-host (Q3) alerts with reasons.

Designed to plug directly into TV5's dashboard/app.py via render() -> None and hand off
selected alerts to V4/V5 using InvestigationContext(entity_type, entity_id, time_seconds).

Standalone run:
    streamlit run dashboard/views/alert_queue.py
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sys

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Compatible with TV5's dashboard/investigation.py once merged into main
try:
    from dashboard.investigation import InvestigationContext  # type: ignore
except ImportError:
    @dataclass(frozen=True)
    class InvestigationContext:  # type: ignore[no-redef]
        entity_type: str
        entity_id: str
        time_seconds: int


def _resolve_tv4_dir() -> Path | None:
    env_out = os.environ.get("LANL_OUT")
    if not env_out:
        return None
    p = Path(env_out) / "tv4"
    return p if p.is_dir() else None


@st.cache_data(show_spinner=False)
def load_alerts(tv4_dir_str: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    tv4_dir = Path(tv4_dir_str)
    # Post-review scores (b5 rules, down-weight only) once apply_exclusions.py has run, same as V7's main curve.
    post = tv4_dir / "alerts_user_day_post_review.parquet"
    ud_path = post if post.is_file() else tv4_dir / "alerts_user_day.parquet"
    hd_path = tv4_dir / "alerts_host_day.parquet"
    ud = pd.read_parquet(ud_path) if ud_path.is_file() else pd.DataFrame()
    hd = pd.read_parquet(hd_path) if hd_path.is_file() else pd.DataFrame()
    return ud, hd


def _format_fanout(row: pd.Series) -> str:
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


def render() -> None:
    st.header("V3 · Alert queue")
    st.caption("LANL relative days 1–58 · scores from causal 7-day rolling baseline (no future leakage)")
    st.markdown(
        "**User:** SOC analyst  ·  **Question:** Which account (Q2) or target host (Q3) should be triaged first, "
        "and is its source host scanning over SMB/RPC (Q5)?  ·  "
        "**Decision:** Prioritize an alert for V4/V5 investigation or dismiss."
    )

    tv4_dir = _resolve_tv4_dir()
    if tv4_dir is None:
        st.info("Set the `LANL_OUT` environment variable to the LANL Parquet folder containing `tv4/` outputs.")
        return

    ud, hd = load_alerts(str(tv4_dir))
    if ud.empty and hd.empty:
        st.info(f"No alert Parquet files found in `{tv4_dir}`. Run `analysis/score_anomalies.py` first.")
        return

    # Shared filter bar
    c1, c2, c3, c4 = st.columns([2.2, 1.8, 1.5, 2.0])
    with c1:
        day_range = st.slider("Relative day range", 1, 58, (4, 30), key="v3_day_range")
    with c2:
        score_mode = st.radio(
            "Scoring mode",
            ["Full (all features)", "No-NTLM (bias control)"],
            horizontal=True,
            key="v3_score_mode",
        )
    with c3:
        top_per_day = st.slider("Target alerts / day", 5, 100, 20, step=5, key="v3_top_per_day")
    with c4:
        search = st.text_input("Filter user or host ID", "", key="v3_search").strip().lower()

    show_rt = st.checkbox(
        "Show red team ground-truth column (evaluation only — hidden in SOC operations)",
        value=False,
        key="v3_show_rt",
    )

    use_no_ntlm = score_mode.startswith("No-NTLM")
    u_score_col = "score_no_ntlm" if use_no_ntlm else "score_full"
    h_score_col = "score_host_q3_no_ntlm" if use_no_ntlm else "score_host_q3"

    n_days = max(1, day_range[1] - day_range[0] + 1)
    max_rows = min(500, top_per_day * n_days)

    tab_user, tab_host = st.tabs(["Account alerts (Q2 + Q5)", "Target host alerts (Q3)"])

    with tab_user:
        if ud.empty:
            st.info("`alerts_user_day.parquet` is empty.")
        else:
            sub = ud[ud["day"].between(day_range[0], day_range[1])].copy()
            if search:
                mask = (
                    sub["user_id"].str.lower().str.contains(search, na=False)
                    | sub["primary_src_comp"].str.lower().str.contains(search, na=False)
                    | sub["top_dst_comp"].str.lower().str.contains(search, na=False)
                )
                sub = sub[mask]
            sub = sub.sort_values(u_score_col, ascending=False).head(max_rows).reset_index(drop=True)

            if sub.empty:
                st.info("No account alerts match the current filter.")
            else:
                display = pd.DataFrame(
                    {
                        "Day": sub["day"].astype(int),
                        "Hour": sub["peak_hour"].astype(int),
                        "Account": sub["user_id"],
                        "Score": sub[u_score_col].round(2),
                        "Source host": sub["primary_src_comp"],
                        "SMB/RPC fan-out (Q5)": sub.apply(_format_fanout, axis=1),
                        "Top target": sub["top_dst_comp"],
                        "Target role": sub.get("dst_role", "unknown"),
                        "New hosts (day)": sub["n_new_user_dst_day"].astype(int),
                        "Reason": sub["reason_text"],
                        "Review rule (down-weighted)": sub.get("review_rule", ""),
                    }
                )
                if show_rt and "is_redteam" in sub.columns:
                    display["Red team"] = sub["is_redteam"]

                event = st.dataframe(
                    display,
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-row",
                    key="v3_user_table",
                )
                selected_rows = event.selection.rows if event and hasattr(event, "selection") else []
                if selected_rows:
                    sel = sub.iloc[selected_rows[0]]
                    if st.button(
                        f"Investigate account {sel['user_id']} (day {int(sel['day'])}, hour {int(sel['peak_hour'])}) in V4 / V5",
                        key="v3_investigate_user_btn",
                    ):
                        _set_context("user", sel["user_id"], int(sel["peak_time_seconds"]))
                        st.success(
                            f"InvestigationContext set: user={sel['user_id']}, "
                            f"relative second={int(sel['peak_time_seconds'])}. Switch to V4 or V5 in the sidebar."
                        )

        st.caption(
            "Note: SMB/RPC fan-out (Q5) is derived from router flows and is available on days 1–23 only "
            "(complete on days 1–15, partial on days 16–23; days 24–58 show N/A)."
        )

    with tab_host:
        if hd.empty:
            st.info("`alerts_host_day.parquet` is empty.")
        else:
            sub_h = hd[hd["day"].between(day_range[0], day_range[1])].copy()
            if search:
                mask = (
                    sub_h["dst_comp"].str.lower().str.contains(search, na=False)
                    | sub_h["sample_new_user"].fillna("").str.lower().str.contains(search, na=False)
                )
                sub_h = sub_h[mask]
            sub_h = sub_h.sort_values(h_score_col, ascending=False).head(max_rows).reset_index(drop=True)

            if sub_h.empty:
                st.info("No target host alerts match the current filter.")
            else:
                display_h = pd.DataFrame(
                    {
                        "Day": sub_h["day"].astype(int),
                        "Hour": sub_h["peak_hour"].astype(int),
                        "Target host": sub_h["dst_comp"],
                        "Host role": sub_h.get("host_role", "unknown"),
                        "Q3 score": sub_h[h_score_col].round(2),
                        "New users (day)": sub_h["n_new_users_day"].astype(int),
                        "New user %": (sub_h["new_user_ratio"] * 100.0).round(1),
                        "Prior users": sub_h["prev_users_on_host"].astype(int),
                        "Sample new user": sub_h["sample_new_user"].fillna(""),
                        "Reason": sub_h["reason_text"],
                    }
                )
                if show_rt and "is_redteam_target" in sub_h.columns:
                    display_h["Red team target"] = sub_h["is_redteam_target"]

                event_h = st.dataframe(
                    display_h,
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-row",
                    key="v3_host_table",
                )
                selected_h = event_h.selection.rows if event_h and hasattr(event_h, "selection") else []
                if selected_h:
                    sel_h = sub_h.iloc[selected_h[0]]
                    if st.button(
                        f"Investigate host {sel_h['dst_comp']} (day {int(sel_h['day'])}, hour {int(sel_h['peak_hour'])}) in V4 / V5",
                        key="v3_investigate_host_btn",
                    ):
                        _set_context("host", sel_h["dst_comp"], int(sel_h["peak_time_seconds"]))
                        st.success(
                            f"InvestigationContext set: host={sel_h['dst_comp']}, "
                            f"relative second={int(sel_h['peak_time_seconds'])}. Switch to V4 or V5 in the sidebar."
                        )

    if "investigation_context" in st.session_state:
        ctx = st.session_state["investigation_context"]
        st.sidebar.caption(
            f"Active V3 handoff: {ctx.entity_type} {ctx.entity_id} @ t={ctx.time_seconds}s"
        )


if __name__ == "__main__":
    st.set_page_config(page_title="V3 · Alert queue", layout="wide")
    render()
