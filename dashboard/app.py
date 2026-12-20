"""Dashboard shell and navigation for the project views."""

import streamlit as st
from html import escape

from dashboard import clock
from dashboard.appearance import sync_appearance
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.views import (
    activity_heatmap,
    alert_queue,
    data_quality,
    entity_profile,
    example,
    host_groups,
    integration_rehearsal,
    master,
    network_rhythm,
    scaling,
    spread_graph,
    threshold_selection,
)
from dashboard.ml_overlay import load_ml_curves
from dashboard.ui import inject_theme, open_view


def threshold_selection_with_ml() -> None:
    """V7 with TV6's Isolation Forest lines once their curves file exists."""
    threshold_selection.render(extra_curves=load_ml_curves())


SOC_MODES = {soc.MANUAL: "On duty", soc.AUTO: "Automatic team"}


def soc_mode_switch() -> None:
    """The SOC replay's mode, shared by every view as the clock is: the person at the dashboard decides the alerts
    (on duty), or the simulated team does (docs/soc-loop.md)."""
    picked = st.radio("SOC", list(SOC_MODES), index=list(SOC_MODES).index(sr.mode(st.session_state)),
                      format_func=SOC_MODES.get, horizontal=True, key="soc_mode_switch",
                      help="On duty: you are the analyst, and each alert waits for your decision. Automatic team: a "
                           "simulated team investigates every alert and is always right, as V7 and the report assume.")
    # Every run, not only on a change: after the server restarts, the page keeps the switch's value while the rest of
    # the session state starts again, and the views would follow the other mode.
    sr.set_mode(st.session_state, picked)


VIEWS = {
    "Master dashboard": master.render,
    "Example view": example.render,
    "Integration rehearsal (synthetic)": integration_rehearsal.render,
    "V1 · Network rhythm": network_rhythm.render,
    "V2 · Hourly activity": activity_heatmap.render,
    "V3 · Alert queue": alert_queue.render,
    "V4 · Entity profile": entity_profile.render,
    "V5 · Spread tree": spread_graph.render,
    "V6 · Machine groups": host_groups.render,
    "V7 · Alert budget": threshold_selection_with_ml,
    "V8 · Data quality": data_quality.render,
    "V9 · Engine scaling": scaling.render,
}


# Navigation code: (short label, view). Short labels keep the row on one line; full names are the report's.
NAV = {
    "Master": ("Overview", "Master dashboard"),
    "V3": ("Alerts", "V3 · Alert queue"),
    "V5": ("Spread", "V5 · Spread tree"),
    "V4": ("Profile", "V4 · Entity profile"),
    "V2": ("Activity", "V2 · Hourly activity"),
    "V1": ("Rhythm", "V1 · Network rhythm"),
    "V6": ("Groups", "V6 · Machine groups"),
    "V7": ("Budget", "V7 · Alert budget"),
    "V8": ("Quality", "V8 · Data quality"),
    "V9": ("Scaling", "V9 · Engine scaling"),
    "Example": ("Example", "Example view"),
    "Rehearsal": ("Rehearsal", "Integration rehearsal (synthetic)"),
}
# Where "next" leads from each investigation view.
ONWARD = {"V1": "V2", "V2": "V4", "V3": "V4", "V4": "V5", "V5": "V6", "V6": "V3", "V7": "V3", "V8": "V1", "V9": "V8"}


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    sync_appearance()
    inject_theme()
    title, controls = st.columns([1.3, 1], vertical_alignment="center")
    title.title("LANL investigation dashboard")
    with controls:
        clock.header()
        soc_mode_switch()
    with st.container(key="workspace_nav"):
        selected = st.segmented_control(
            "Dashboard view", list(NAV), default="Master", required=True,
            format_func=lambda code: NAV[code][0] if not code.startswith("V") else f"{code} {NAV[code][0]}",
            key="dashboard_view", label_visibility="collapsed", width="stretch",
        )
    selected = selected or "Master"
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and selected != "Master":
        st.html(f'<div class="context-strip">Selected alert: {escape(ctx.entity_type)} <b>{escape(ctx.entity_id)}</b>'
                f' · flagged hour starts at {escape(clock.moment(ctx.time_seconds))}</div>')
    view_name = NAV[selected][1]
    render = VIEWS[view_name]
    with st.container(key="dashboard_page"):
        if render is None:
            st.header(view_name)
            st.info("This view has not been integrated yet.")
        else:
            render()
    if selected in ONWARD:
        st.divider()
        back, onward = st.columns(2)
        with back:
            open_view("Master", "← Overview", "workspace_overview")
        with onward:
            open_view(ONWARD[selected], key="workspace_next")


if __name__ == "__main__":
    main()
