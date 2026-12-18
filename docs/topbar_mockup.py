"""A layout reference for the dashboard's top bar, not code to merge as it is.

One fixed bar in place of Streamlit's own header, so it stays in sight as the page scrolls: the dashboard's name on
the left, the views as text tabs in the middle, the clock on the right (the simulated moment, Play, and an icon that
opens the time settings). Every view shows the data up to that moment, so it is the largest text in the bar. The bar
lines up with the page's content (80 px each side).

Run it from the repo root: streamlit run topbar_mockup.py
Only the layout is real. The clock starts at day 9 12:00, Play does nothing and the icon opens a placeholder; the
view names and their order are examples. The CSS uses Streamlit's internal names (data-testid, st-key-* classes), so
check it again after a Streamlit upgrade.
"""
import streamlit as st

from dashboard import clock
from dashboard.app import VIEWS

INK, MUTED, LINE = "#172033", "#64748b", "#e2e8f0"
BAR_PX, SIDE_PX = 56, 80  # the bar's height; the page's side padding in a wide layout, so the bar lines up with it

st.set_page_config(page_title="LANL investigation dashboard", layout="wide", initial_sidebar_state="collapsed")
st.html(f"""<style>
/* Streamlit's header (Deploy, menu) gives way to the bar, which stays at the top as the page scrolls */
[data-testid=stHeader] {{display: none}}
.st-key-topbar {{position: fixed; top: 0; left: 0; right: 0; z-index: 999; height: {BAR_PX}px;
  padding: 0 {SIDE_PX}px; background: #ffffff; border-bottom: 1px solid {LINE}}}
[data-testid=stMainBlockContainer] {{padding-top: calc({BAR_PX}px + 1.25rem)}}

/* text in the bar: no paragraph margins; the moment larger and bolder than the rest */
.st-key-topbar p {{margin: 0}}
.st-key-topbar [data-testid=stMarkdownContainer] {{margin-bottom: 0}}
.st-key-bar_name p {{font-size: 0.9375rem; line-height: 22.4px; font-weight: 600; color: {INK}; white-space: nowrap}}
.st-key-bar_time p {{font-size: 1.25rem; line-height: 28px; font-weight: 700; color: {INK}; white-space: nowrap}}

/* the views as text tabs: grey, the open one dark and underlined at the bar's bottom edge */
.st-key-bar_nav {{flex: 1 1 auto; align-self: center; justify-content: center; height: {BAR_PX - 1}px}}
.st-key-bar_nav [data-testid=stElementContainer], .st-key-bar_nav [data-testid=stButtonGroup] {{height: {BAR_PX - 1}px}}
.st-key-bar_nav [data-testid=stButtonGroup] > div {{gap: 0.25rem; height: {BAR_PX - 1}px; margin: 0; padding: 0;
  flex-wrap: nowrap}}
.st-key-bar_nav button {{background: transparent !important; border: none !important; border-radius: 0 !important;
  height: {BAR_PX - 1}px; padding: 0 0.85rem; color: {MUTED}; box-shadow: none}}
.st-key-bar_nav button:hover {{color: {INK}}}
.st-key-bar_nav button[aria-checked=true] {{color: {INK}; box-shadow: inset 0 -2px 0 {INK}}}
.st-key-bar_nav button[aria-checked=true] p {{font-weight: 600; color: {INK}}}

/* Play and the clock icon: the same height; the icon alone, without the popover's arrow */
.st-key-bar_play button, .st-key-bar_clock button {{min-height: 34px; height: 34px; padding: 0 0.7rem}}
.st-key-bar_clock [data-testid=stPopoverButton] {{width: 34px; padding: 0; justify-content: center}}
.st-key-bar_clock [data-testid=stPopoverButton] > div > div:last-child:not(:first-child) {{display: none}}
.st-key-bar_clock [data-testid=stIconMaterial] {{transform: translateY(-1px)}}

/* the open tab names the view, so a view need not repeat it as a big title (V5 will drop its own) */
[data-testid=stElementContainer]:has(h2#spread-graph) {{display: none}}
</style>""")

st.session_state[clock.SHELL_KEY] = True
st.session_state.setdefault(clock.VALUE_KEY, clock.value(9, 12))
ORDER = ["V3 · Alert queue", "V5 · Spread graph", "V4 · Entity profile", "V2 · Activity heatmap",
         "V1 · Network rhythm", "V7 · Threshold selection", "V8 · Data quality"]  # an example; names, order and
# grouping by user are for the team to settle

with st.container(key="topbar", horizontal=True, vertical_alignment="center", gap="large"):
    st.container(key="bar_name", width="content").markdown("LANL investigation dashboard")
    with st.container(key="bar_nav", horizontal=True, vertical_alignment="center"):
        view = st.segmented_control("View", [name.split(" · ")[1] for name in ORDER], default="Spread graph",
                                    key="dashboard_view", label_visibility="collapsed")
    with st.container(horizontal=True, vertical_alignment="center", gap="small", width="content"):
        day, hour = clock.day_hour(clock.now())
        st.container(key="bar_time", width="content").markdown(f"Day {day} {hour:02d}:00")
        st.container(key="bar_play", width="content").button("Play", icon=":material/play_arrow:")
        with (st.container(key="bar_clock", width="content"),
              st.popover("", icon=":material/schedule:", help="Set the day, hour and step")):
            st.caption("The clock's settings go here: day, hour, step, +1 h, +1 day.")

selected = next(name for name in ORDER if name.endswith(view or "Spread graph"))
if VIEWS[selected]:
    VIEWS[selected]()
else:
    st.subheader(view)
