"""Dashboard shell and navigation for the project views."""

import streamlit as st
from html import escape

from dashboard import clock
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
    st.set_page_config(page_title="LANL Sentinel | Security operations", page_icon="◈", layout="wide", initial_sidebar_state="collapsed")
    inject_theme()
    with st.container(key="topbar", horizontal=True, vertical_alignment="center", gap="medium"):
        st.container(key="bar_name", width="stretch").html(
            '<div class="brand"><div class="brand-symbol">◈</div><div><div class="brand-name">LANL / SENTINEL</div>'
            '<div class="brand-sub">LATERAL MOVEMENT INTELLIGENCE</div></div></div>')
        with st.container(key="bar_clock_group", width="content"):
            clock.header(compact=True)
    with st.container(key="workspace_nav"):
        selected = st.segmented_control(
            "Dashboard view", list(NAV), default="Master", required=True,
            format_func=lambda code: f"{NAV[code][0]}" if not code.startswith("V") else f"{code} {NAV[code][0]}",
            key="dashboard_view", label_visibility="collapsed", width="stretch",
        )
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and selected != "Master":
        st.html(f'<div class="context-strip">INVESTIGATION CONTEXT &nbsp; / &nbsp; '
                f'{escape(ctx.entity_type.upper())} <b>{escape(ctx.entity_id)}</b> &nbsp; · &nbsp; '
                f'Flagged hour: {escape(clock.moment(ctx.time_seconds))}</div>')
    view_name = NAV[selected or "Master"][1]
    render = VIEWS[view_name]
    with st.container(key="dashboard_page"):
        if render is None:
            st.header(view_name)
            st.info("This view has not been integrated yet.")
        else:
            render()
    if selected in ("V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9"):
        st.divider()
        targets = {"V1": "V2", "V2": "V4", "V3": "V4", "V4": "V5", "V5": "V6",
                   "V6": "V3", "V7": "V3", "V8": "V1", "V9": "V8"}
        back, onward = st.columns(2)
        with back: open_view("Master", "← Supervisor overview", "workspace_overview")
        with onward: open_view(targets[selected], key="workspace_next")
    st.html('<div class="footer">LANL / SENTINEL &nbsp; · &nbsp; 58-DAY HISTORICAL DATASET &nbsp; · &nbsp; EVIDENCE BEFORE INFERENCE</div>')


if __name__ == "__main__":
    main()
