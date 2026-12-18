"""Local dashboard shell; individual project views will be added by their owners."""

import streamlit as st

from dashboard import clock
from dashboard.views import (
    activity_heatmap,
    alert_queue,
    data_quality,
    entity_profile,
    example,
    host_groups,
    integration_rehearsal,
    network_rhythm,
    scaling,
    spread_graph,
    threshold_selection,
)
from dashboard.ml_overlay import load_ml_curves


def threshold_selection_with_ml() -> None:
    """V7 with TV6's Isolation Forest lines once their curves file exists."""
    threshold_selection.render(extra_curves=load_ml_curves())


VIEWS = {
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


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    title, controls = st.columns([1.3, 1], vertical_alignment="center")
    title.title("LANL investigation dashboard")
    with controls:
        clock.header()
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
