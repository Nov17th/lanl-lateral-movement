"""Dashboard shell and navigation for the project views."""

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


NAV = {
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


def _shell_css() -> None:
    st.html("""<style>
    :root { --lanl-bar-height: 62px; --lanl-bar-side: clamp(1rem, 4vw, 5rem); }
    [data-testid="stHeader"] { display: none; }
    [data-testid="stMainBlockContainer"] {
      padding-top: calc(var(--lanl-bar-height) + 1.25rem);
      padding-left: var(--lanl-bar-side); padding-right: var(--lanl-bar-side);
      max-width: 100%;
    }
    .st-key-topbar {
      position: fixed; z-index: 999; inset: 0 0 auto 0;
      height: var(--lanl-bar-height); padding: 0 var(--lanl-bar-side);
      background: #fff; border-bottom: 1px solid #e2e8f0;
      box-shadow: 0 3px 12px rgba(23,32,51,.05);
    }
    .st-key-topbar > [data-testid="stHorizontalBlock"] { height: 100%; flex-wrap: nowrap; }
    .st-key-topbar p { margin: 0; }
    .st-key-bar_name { flex: 0 0 auto; }
    .st-key-bar_name p { color: #172033; font-size: .94rem; font-weight: 700; white-space: nowrap; }
    .st-key-bar_nav { min-width: 0; flex: 1 1 auto; overflow-x: auto; scrollbar-width: thin; }
    .st-key-bar_nav [data-testid="stButtonGroup"] > div { flex-wrap: nowrap; }
    .st-key-bar_nav button {
      border: 0 !important; border-radius: 0 !important; background: transparent !important;
      box-shadow: none !important; min-height: 59px; padding: 0 .65rem;
      color: #64748b; white-space: nowrap;
    }
    .st-key-bar_nav button:hover { color: #172033; background: #f8fafc !important; }
    .st-key-bar_nav button[aria-checked="true"] {
      color: #1d4ed8; box-shadow: inset 0 -3px 0 #2563eb !important;
    }
    .st-key-bar_nav button[aria-checked="true"] p { color: #1d4ed8; font-weight: 700; }
    .st-key-bar_clock_group { flex: 0 0 auto; }
    .st-key-bar_time p { color: #172033; font-size: 1.2rem; font-weight: 700; white-space: nowrap; }
    .st-key-bar_play button { min-height: 35px; padding: 0 .7rem; }
    .st-key-bar_clock [data-testid="stPopoverButton"] {
      width: 36px; min-height: 35px; padding: 0; justify-content: center;
    }
    .st-key-bar_clock [data-testid="stPopoverButton"] > div > div:last-child:not(:first-child) { display: none; }
    .st-key-dashboard_page { scroll-margin-top: calc(var(--lanl-bar-height) + 1rem); }
    @media (max-width: 900px) {
      :root { --lanl-bar-height: 106px; }
      .st-key-topbar > [data-testid="stHorizontalBlock"] { flex-wrap: wrap; column-gap: .5rem; }
      .st-key-bar_nav { order: 3; flex: 0 0 100%; height: 44px; }
      .st-key-bar_nav button { min-height: 42px; }
      .st-key-bar_clock_group { margin-left: auto; }
    }
    @media (max-width: 540px) {
      .st-key-bar_name p { font-size: .82rem; }
      .st-key-bar_time p { font-size: 1rem; }
      .st-key-bar_play button { padding: 0 .4rem; }
    }
    </style>""")


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    _shell_css()
    with st.container(key="topbar", horizontal=True, vertical_alignment="center", gap="medium"):
        st.container(key="bar_name", width="content").markdown("LANL · Investigation")
        with st.container(key="bar_nav", width="stretch"):
            selected = st.segmented_control(
                "Dashboard view", list(NAV), default="V5", required=True,
                format_func=lambda code: f"{code} {NAV[code][0]}" if code.startswith("V") else NAV[code][0],
                key="dashboard_view", label_visibility="collapsed", wrap=False, width="stretch",
            )
        with st.container(key="bar_clock_group", width="content"):
            clock.header(compact=True)

    view_name = NAV[selected or "V5"][1]
    render = VIEWS[view_name]
    with st.container(key="dashboard_page"):
        if render is None:
            st.header(view_name)
            st.info("This view has not been integrated yet.")
        else:
            render()


if __name__ == "__main__":
    main()
