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


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    sync_appearance()
    title, controls = st.columns([1.3, 1], vertical_alignment="center")
    title.title("LANL investigation dashboard")
    with controls:
        clock.header()
        soc_mode_switch()
    labels = {"Example": "Example view", "Rehearsal": "Integration rehearsal (synthetic)"}
    labels.update({name.split(" · ")[0]: name for name in VIEWS if " · " in name})
    tab = st.radio("Dashboard view", list(labels), horizontal=True, key="dashboard_view", label_visibility="collapsed")
    selected = labels[tab]
    render = VIEWS[selected]
    if render is None:
        st.header(selected)
        st.info("This view has not been integrated yet.")
    else:
        render()


if __name__ == "__main__":
    main()
