"""Dashboard shell and navigation for the project views."""

import streamlit as st

from dashboard import clock
from dashboard.appearance import CURRENT, RESTORED, PRESENTATION_KEY, presentation, sync_appearance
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
from dashboard.ui import inject_theme, open_view, workspace_name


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
    "V2 · Activity heatmap": activity_heatmap.render,
    "V3 · Alert queue": alert_queue.render,
    "V4 · Entity profile": entity_profile.render,
    "V5 · Spread graph": spread_graph.render,
    "V6 · Host clusters (optional)": host_groups.render,
    "V7 · Threshold selection": threshold_selection_with_ml,
    "V8 · Data quality": data_quality.render,
    "V9 · Scaling": scaling.render,
}


NAV = {
    "Master": ("Overview", "Master dashboard"),
    "V3": ("Alerts", "V3 · Alert queue"),
    "V5": ("Spread", "V5 · Spread graph"),
    "V4": ("Profile", "V4 · Entity profile"),
    "V2": ("Activity", "V2 · Activity heatmap"),
    "V1": ("Rhythm", "V1 · Network rhythm"),
    "V6": ("Clusters", "V6 · Host clusters (optional)"),
    "V7": ("Thresholds", "V7 · Threshold selection"),
    "V8": ("Quality", "V8 · Data quality"),
    "V9": ("Scaling", "V9 · Scaling"),
    "Example": ("Example", "Example view"),
    "Rehearsal": ("Rehearsal", "Integration rehearsal (synthetic)"),
}


def _remember_view(widget_key: str) -> None:
    """Keep the selected view when the navigation widget changes layout."""
    st.session_state["dashboard_view"] = st.session_state[widget_key]


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    sync_appearance()
    if presentation() == CURRENT:
        inject_theme()
    title, controls = st.columns([1.3, 1], vertical_alignment="center")
    title.title("LANL investigation dashboard")
    with controls:
        clock.header()
        soc_mode_switch()
    active_view = st.session_state.get("dashboard_view", "Master")
    if active_view not in NAV:
        active_view = "Master"
    st.session_state["dashboard_view"] = active_view
    with st.container(key="workspace_nav"):
        nav_col, preset_col = st.columns([8, 1], vertical_alignment="center")
        if presentation() == RESTORED:
            st.session_state["dashboard_view_previous"] = active_view
            tab = nav_col.radio(
                "Dashboard view", list(NAV), horizontal=True,
                format_func=lambda code: code if code.startswith("V") else NAV[code][0],
                key="dashboard_view_previous", label_visibility="collapsed",
                on_change=_remember_view, args=("dashboard_view_previous",),
            )
        else:
            st.session_state["dashboard_view_current"] = active_view
            tab = nav_col.segmented_control(
                "Dashboard view", list(NAV), required=True,
                format_func=lambda code: f"{code} {workspace_name(code)}" if code.startswith("V")
                else NAV[code][0],
                key="dashboard_view_current", label_visibility="collapsed", width="stretch",
                on_change=_remember_view, args=("dashboard_view_current",),
            )
        with preset_col.popover("Display", width="stretch"):
            st.radio("Presentation", [CURRENT, RESTORED], key=PRESENTATION_KEY,
                     help="Previous GUI restores the earlier radio navigation, view names, and light chart style. Master remains available.")
    selected = NAV[tab][1]
    render = VIEWS[selected]
    if render is None:
        st.header(selected)
        st.info("This view has not been integrated yet.")
    else:
        render()
    if tab != "Master":
        open_view("Master", "Back to overview", "workspace_overview")


if __name__ == "__main__":
    main()
