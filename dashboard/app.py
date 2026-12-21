"""Dashboard shell: one bar at the top with the views, the shared clock and the SOC switch."""

import streamlit as st

from dashboard import clock
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.views import (
    activity_heatmap,
    alert_queue,
    data_quality,
    entity_profile,
    host_groups,
    network_rhythm,
    overview,
    scaling,
    spread_graph,
    threshold_selection,
)
from dashboard.ml_overlay import load_ml_curves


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
    "Overview": overview.render,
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
# The synthetic example and the integration rehearsal stay runnable on their own
# (streamlit run dashboard/views/example.py), not in the menu.
TABS = {name.split(" · ")[0]: name for name in VIEWS}   # Overview, V1 ... V9
SHORT = {"Overview": "", "V1": "Rhythm", "V2": "Activity", "V3": "Alerts", "V4": "Profile", "V5": "Spread",
         "V6": "Groups", "V7": "Budget", "V8": "Quality", "V9": "Scaling"}
FIRST_VIEW = "Overview"   # the shift starts with where things stand: the network, the alerts, the cut-offs, the data
# Each view's widget keys. Streamlit drops a widget's value while it is off the page, and a value kept in session
# state alone comes back to the script but not to the widget on screen, which then sends its default with the next
# click. So the shell notes each view's settings at the end of every run and gives them back as the view is drawn
# again: set before the widgets, the widgets show them. Only plain values, and no button, whose value Streamlit
# refuses to set; a table's or a chart's selection is not plain (V3 keeps its own).
KEY_PREFIXES = {"Overview": ("ov_",), "V1": ("v1_",), "V2": ("v2_",), "V3": ("v3_",), "V4": ("v4_", "v4proc_"),
                "V5": ("v5_",), "V6": ("v6_",), "V7": ("v7_",), "V8": ("v8_",), "V9": ("v9_",)}
KEPT_KEY, SHOWN_KEY = "shell_kept", "shell_shown"  # the settings noted per key, and the view of the last run
PLAIN = (bool, int, float, str, type(None))


def _plain(value) -> bool:
    return isinstance(value, PLAIN) or (isinstance(value, (list, tuple)) and all(isinstance(v, PLAIN) for v in value))


def _session():
    """Streamlit's session state behind st.session_state: it says which keys are widgets of what kind, and which were
    set by code in this run. Internal, so every use falls back to doing nothing if it changes."""
    from streamlit.runtime.state import get_session_state
    return get_session_state()


def note_settings(shown: str) -> None:
    """At the end of a run: the shown view's widget values, as the next visit should find them."""
    kept = st.session_state.setdefault(KEPT_KEY, {})
    st.session_state[SHOWN_KEY] = shown
    try:
        state = _session()._state
        widgets = state._new_widget_state.widget_metadata
        for key in list(st.session_state.keys()):
            if not str(key).startswith(KEY_PREFIXES[shown]):
                continue
            meta = widgets.get(state._get_widget_id(key))  # None: a plain key, not a widget
            if meta is not None and "trigger" not in meta.value_type and _plain(value := st.session_state[key]):
                kept[key] = value
    except Exception:
        return


def give_back_settings(shown: str) -> None:
    """Before a view is drawn after another one: its settings as it was left, except those code set in this run (a
    hand-off from another view, say)."""
    if st.session_state.get(SHOWN_KEY) == shown:
        return
    try:
        set_now = _session().is_new_state_value
    except Exception:
        return
    for key, value in st.session_state.get(KEPT_KEY, {}).items():
        if key.startswith(KEY_PREFIXES[shown]) and not set_now(key):
            st.session_state[key] = value


INK, MUTED, LINE = "#172033", "#64748b", "#e2e8f0"
BAR_PX, BAR2_PX, SIDE = 56, 100, "2.5rem"   # the bar's height on one and on two rows; the page's side padding
# One bar in place of Streamlit's own header (Deploy and its menu): the name on the left, the views as text tabs, the
# clock and the SOC switch on the right. It stays at the top as the page scrolls; a narrower window gets two rows
# (tabs below), and a phone-sized one a bar that scrolls with the page. The CSS uses Streamlit's internal names
# (data-testid, st-key-*): check it after a Streamlit upgrade.
BAR_CSS = f"""<style>
[data-testid=stHeader] {{display: none}}
[data-testid=stMainBlockContainer] {{padding: calc({BAR_PX}px + 1rem) {SIDE} 3rem}}
.st-key-topbar {{position: fixed; top: 0; left: 0; right: 0; z-index: 999; height: {BAR_PX}px; padding: 0 {SIDE};
  background: #ffffff; border-bottom: 1px solid {LINE}; flex-wrap: nowrap}}
.st-key-topbar p {{margin: 0}}
.st-key-topbar [data-testid=stMarkdownContainer] {{margin-bottom: 0}}
.st-key-bar_name p {{font-size: 0.9375rem; font-weight: 600; color: {INK}; white-space: nowrap}}
.st-key-bar_time p {{font-size: 1.25rem; font-weight: 700; color: {INK}; white-space: nowrap}}
.st-key-bar_nav {{flex: 1 1 auto; justify-content: center}}
.st-key-bar_nav [data-testid=stButtonGroup] > div {{gap: 0.1rem; flex-wrap: nowrap; justify-content: center}}
.st-key-bar_nav button {{background: transparent !important; border: none !important; border-radius: 0 !important;
  padding: 0.35rem 0.4rem; color: {MUTED}; box-shadow: none}}
.st-key-bar_nav button p {{font-size: 0.875rem}}
.st-key-bar_nav button:hover {{color: {INK}}}
.st-key-bar_nav button[aria-checked=true] {{color: {INK}; box-shadow: inset 0 -2px 0 {INK}}}
.st-key-bar_nav button[aria-checked=true] p {{font-weight: 600; color: {INK}}}
.st-key-bar_play button, .st-key-bar_clock button {{min-height: 34px; height: 34px; padding: 0 0.7rem}}
.st-key-bar_clock [data-testid=stPopoverButton] {{width: 34px; padding: 0; justify-content: center}}
.st-key-bar_clock [data-testid=stPopoverButton] > div > div:last-child:not(:first-child) {{display: none}}
.st-key-bar_time .bar-note {{font-size: 0.8125rem; font-weight: 500; color: {MUTED}; margin-left: 0.4rem}}
/* Narrower than about 1350 px: two rows, the name and the clock above, the tabs below. Below 800 px the bar
   scrolls with the page instead of staying on top. */
@media (max-width: 1349px) {{
  [data-testid=stMainBlockContainer] {{padding-top: calc({BAR2_PX}px + 1rem)}}
  .st-key-topbar {{height: {BAR2_PX}px; flex-wrap: wrap; align-content: center; row-gap: 0}}
  .st-key-topbar > div:has(> .st-key-bar_right) {{margin-left: auto}}
  .st-key-topbar > div:has(> .st-key-bar_nav) {{order: 3; flex: 1 1 100%}}
  .st-key-bar_nav {{justify-content: flex-start; margin-left: -0.4rem}}   /* the first tab's text under the name */
  .st-key-bar_nav [data-testid=stButtonGroup] > div {{justify-content: flex-start}}
}}
@media (max-width: 799px) {{
  [data-testid=stMainBlockContainer] {{padding-top: 0.75rem}}
  .st-key-topbar {{position: static; height: auto; padding: 0.35rem 0}}
  .st-key-bar_nav [data-testid=stButtonGroup] > div {{flex-wrap: wrap}}
}}
</style>"""


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
    st.html(BAR_CSS)
    with st.container(key="topbar", horizontal=True, vertical_alignment="center", gap="medium"):
        st.container(key="bar_name", width="content").markdown("LANL investigation dashboard")
        with st.container(key="bar_nav", horizontal=True, vertical_alignment="center"):
            tab = st.segmented_control("View", list(TABS), default=FIRST_VIEW, required=True,
                                       format_func=lambda code: f"{code} {SHORT[code]}".strip(), key="dashboard_view",
                                       label_visibility="collapsed")
        with st.container(key="bar_right", horizontal=True, vertical_alignment="center", gap="small",
                          width="content"):
            # The SOC switch sits with the clock's settings; the bar names the mode after the moment.
            clock.header(compact=True, note=SOC_MODES[sr.mode(st.session_state)], extra=soc_mode_switch)
    shown = tab or FIRST_VIEW
    give_back_settings(shown)
    VIEWS[TABS[shown]]()
    note_settings(shown)


if __name__ == "__main__":
    main()
