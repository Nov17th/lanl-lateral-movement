"""A Plotly chart drawn once and then changed in place.

st.plotly_chart gives a chart a new identity whenever its figure changes, even with a key, so at every step of the
dashboard's clock the browser throws the chart away and draws a new one. live_chart keeps one chart element per key
and calls Plotly.react on it, which redraws only what changed.

It needs st.components.v2 with the isolate_styles option of component() (Streamlit 1.53 and later). The plotly.js
it runs is the one in the installed plotly package, so it matches the figure's JSON and needs no network: a copy sits
in a temporary folder, served through st.components.v1, which serves the files of a declared component.
"""
import json
import shutil
import tempfile
from pathlib import Path

import plotly
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components_v1
from streamlit.components.v2 import component
from dashboard.appearance import palette, themed_figure

# plotly.js is loaded once per page, then window.Plotly is put back, so Streamlit's own charts keep their Plotly.
_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const shared = (window.__liveChart = window.__liveChart || { loading: null });
  if (!shared.loading) {
    shared.loading = new Promise((resolve, reject) => {
      const before = window.Plotly;
      const script = document.createElement("script");
      script.src = new URL(data.src, document.baseURI).href;
      script.onload = () => {
        const plotly = window.Plotly;
        if (before) window.Plotly = before;
        resolve(plotly);
      };
      script.onerror = () => {
        shared.loading = null;
        reject(new Error("plotly.js did not load from " + script.src));
      };
      document.head.appendChild(script);
    });
  }
  let chart = parentElement.querySelector("div.live-chart");
  if (!chart) {
    chart = document.createElement("div");
    chart.className = "live-chart";
    chart.flashed = data.flash && data.flash.token;  // a chart drawn anew (the page reloaded) sends no ring
    parentElement.appendChild(chart);
    // plotly.js follows the window's size only; this follows the chart's own, as when the sidebar is closed
    shared.loading.then((Plotly) => new ResizeObserver(() => {
      if (chart.data && chart.offsetParent) Plotly.Plots.resize(chart);  // not while the chart is gone or hidden
    }).observe(chart));
  }
  chart.style.height = data.figure.layout.height + "px";  // keeps the room while plotly.js loads
  chart.sendClick = setTriggerValue;  // the click handler below is set up once and sends through the latest run's
  chart.reveal = data.reveal;
  shared.loading
    .then((Plotly) => {
      if (chart.data) Plotly.Fx.unhover(chart);  // a hover label of the last figure would stay up over the new one
      return Plotly.react(chart, data.figure.data, data.figure.layout, data.config);
    })
    .then(() => {
      if (!chart.clicks) {
        chart.clicks = true;
        chart.on("plotly_click", (event) => {
          chart.onPoint = true;
          const point = event.points && event.points[0];
          if (point && point.customdata !== undefined) {
            chart.sendClick("clicked", point.customdata);
            if (chart.reveal && !chart.reveal.skip.includes(point.customdata)) reveal(chart.reveal.selector);
          }
        });
        // A click on the chart's empty space sends "", as clicking off a choice clears it in most charts. plotly_click
        // comes first, on the same click, when a point was hit.
        chart.addEventListener("click", (event) => {
          if (!chart.onPoint && !event.target.closest(".modebar")) chart.sendClick("clicked", "");
          chart.onPoint = false;
        });
      }
      if (data.flash && data.flash.token !== chart.flashed) {
        chart.flashed = data.flash.token;
        flash(chart, data.flash.trace, data.flash.keep);
      }
      if (data.fresh && data.fresh.length) fadeIn(chart, new Set(data.fresh));
    })
    .catch((error) => { chart.textContent = "The chart could not be drawn: " + error.message; });
}

// Fades in the points, and the names, of the hosts given: what the clock's last step added is seen as it appears.
function fadeIn(chart, hosts) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const appear = (element) => element.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 900, easing: "ease-in" });
  chart.querySelectorAll(".scatterlayer .trace").forEach((layer) => {
    const trace = layer.__data__ && layer.__data__[0] && layer.__data__[0].trace;
    const points = layer.querySelectorAll(".points path");
    ((trace && trace.customdata) || []).forEach((host, k) => { if (hosts.has(host) && points[k]) appear(points[k]); });
    layer.querySelectorAll(".text text").forEach((name) => { if (hosts.has(name.textContent)) appear(name); });
  });
}

// Scrolls the first shown element the selector names (one in a tab that is not open is not shown) to the top of the
// screen if it is off screen (or under the page's header).
function reveal(selector) {
  const element = [...document.querySelectorAll(selector)].find((e) => e.getClientRects().length);
  const header = document.querySelector(".st-key-topbar") || document.querySelector("[data-testid=stHeader]");
  if (!element) return;
  const box = element.getBoundingClientRect();
  if (box.top < (header ? header.getBoundingClientRect().bottom : 0) || box.bottom > window.innerHeight)
    element.scrollIntoView({ block: "start", behavior: "smooth" });
}

// Scrolls the trace's first point to the middle of the screen if it is off screen (or under the page's header), then
// sends one ring out from it twice, in its outline colour: a ring that grows and fades draws the eye without blinking
// the point itself. `keep` names a sticky element: while it is held in place, the scroll stops where it would come
// loose, so what was just clicked in it does not move under the pointer.
function flash(chart, name, keep) {
  const index = chart._fullData.findIndex((trace) => trace.name === name);
  if (index < 0) return;
  const trace = chart._fullData[index], layout = chart._fullLayout, size = trace.marker.size;
  const ring = document.createElement("div");
  ring.style.cssText = `position:absolute;pointer-events:none;box-sizing:border-box;border-radius:50%;
    left:${layout.xaxis._offset + layout.xaxis.l2p(trace.x[0]) - size / 2}px;width:${size}px;height:${size}px;
    top:${layout.yaxis._offset + layout.yaxis.l2p(trace.y[0]) - size / 2}px;
    border:2px solid ${trace.marker.line.color}`;
  chart.style.position = "relative";
  chart.appendChild(ring);
  const box = ring.getBoundingClientRect(), header = document.querySelector(".st-key-topbar") || document.querySelector("[data-testid=stHeader]");
  const off = box.top < (header ? header.getBoundingClientRect().bottom : 0) || box.bottom > window.innerHeight;
  if (off) {
    let page = chart.parentElement;
    while (page && !(/(auto|scroll)/.test(getComputedStyle(page).overflowY) && page.scrollHeight > page.clientHeight))
      page = page.parentElement;
    page = page || document.scrollingElement;
    let top = page.scrollTop + box.top + box.height / 2 - page.getBoundingClientRect().top - page.clientHeight / 2;
    const kept = keep && document.querySelector(keep);
    if (kept) {
      const stuckAt = parseFloat(getComputedStyle(kept).top), above = kept.parentElement.getBoundingClientRect().top;
      if (kept.getBoundingClientRect().top <= stuckAt + 1) top = Math.max(top, page.scrollTop - (stuckAt - above));
    }
    page.scrollTo({ top, behavior: "smooth" });
  }
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return ring.remove();
  ring.animate([{ transform: "scale(1)", opacity: 0.8 }, { transform: "scale(3)", opacity: 0 }],
               { duration: 600, iterations: 2, easing: "ease-out", delay: off ? 500 : 0, fill: "both" })
    .onfinish = () => ring.remove();
}
"""


def _plotly_js_folder():
    """A temporary folder holding the installed package's plotly.min.js, one folder per plotly version."""
    source = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    folder = Path(tempfile.gettempdir()) / f"lanl_live_chart_plotly_{plotly.__version__}"
    folder.mkdir(exist_ok=True)
    target = folder / "plotly.min.js"
    if not target.exists() or target.stat().st_size != source.stat().st_size:
        shutil.copyfile(source, target)
    return folder


_FILES = components_v1.declare_component("live_chart_files", path=str(_plotly_js_folder()))
_CHART = component("live_chart", js=_JS, isolate_styles=False)
STREAMLIT_TEXT = (49, 51, 63)  # Streamlit's default text colour, for a theme that sets none


def _rgba(hex_color, alpha):
    digits = (hex_color or "").lstrip("#")
    rgb = tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4)) if len(digits) == 6 else STREAMLIT_TEXT
    return f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {alpha})"


def as_streamlit_draws_it(figure):
    """A copy of `figure` with the defaults st.plotly_chart's "streamlit" theme puts in every figure's template, so
    the chart looks the same as there: the 8 px between the plot and its tick labels, the hover label, and the theme's
    text colour and font for any text the figure does not style itself. Values the figure sets still win."""
    colors = palette()
    text, background = colors["text"], colors["panel"]
    font = {"family": '"Source Sans", sans-serif', "size": 12, "color": _rgba(text, 0.7)}
    figure = themed_figure(figure)
    figure.layout.template.layout.update(
        font=font, margin={"pad": 8}, paper_bgcolor=background, plot_bgcolor=background,
        hoverlabel={"bgcolor": background, "bordercolor": _rgba(text, 0.2), "align": "left", "font": font})
    return figure


def live_chart(figure, key, config=None, on_click=None, flash=None, reveal=None, fresh=None):
    """Draw `figure` the first time this key is seen, then change that chart in place on every later call.
    on_click: called with the customdata of a point clicked, or "" for a click on empty space, before the rerun the
    click starts.
    flash: {"token", "trace", "keep"}; a token not seen before sends a ring out from the named trace's first point,
    after scrolling it into view when it is off screen, but not so far that the sticky element `keep` (a CSS selector)
    comes loose.
    reveal: {"selector", "skip"}; a click on a point whose customdata is not in skip scrolls the first shown element
    the CSS selector names to the top of the screen, when it is off screen.
    fresh: customdata (and text) of points to fade in as they are drawn."""
    drawn = as_streamlit_draws_it(figure)
    if drawn.layout.height is None:
        drawn.update_layout(height=450)
    spec = json.loads(drawn.to_json())
    callbacks = {"on_clicked_change": lambda: on_click(st.session_state[key]["clicked"])} if on_click else {}
    _CHART(key=key, height=spec["layout"]["height"],
           data={"figure": spec, "config": {**(config or {}), "responsive": True}, "flash": flash,
                          "reveal": reveal, "fresh": fresh or [], "src": f"component/{_FILES.name}/plotly.min.js"},
           **callbacks)
