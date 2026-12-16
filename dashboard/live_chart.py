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

# plotly.js is loaded once per page, then window.Plotly is put back, so Streamlit's own charts keep their Plotly.
_JS = """
export default function (component) {
  const { data, parentElement } = component;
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
    parentElement.appendChild(chart);
    // plotly.js follows the window's size only; this follows the chart's own, as when the sidebar is closed
    shared.loading.then((Plotly) => new ResizeObserver(() => {
      if (chart.data) Plotly.Plots.resize(chart);
    }).observe(chart));
  }
  chart.style.height = data.figure.layout.height + "px";  // keeps the room while plotly.js loads
  shared.loading
    .then((Plotly) => Plotly.react(chart, data.figure.data, data.figure.layout, data.config))
    .catch((error) => { chart.textContent = "The chart could not be drawn: " + error.message; });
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
    text, background = st.get_option("theme.textColor"), st.get_option("theme.backgroundColor") or "#ffffff"
    font = {"family": '"Source Sans", sans-serif', "size": 12, "color": _rgba(text, 0.7)}
    figure = go.Figure(figure)
    figure.layout.template.layout.update(
        font=font, margin={"pad": 8}, paper_bgcolor=background, plot_bgcolor=background,
        hoverlabel={"bgcolor": background, "bordercolor": _rgba(text, 0.2), "align": "left", "font": font})
    return figure


def live_chart(figure, key, config=None):
    """Draw `figure` the first time this key is seen, then change that chart in place on every later call."""
    spec = json.loads(as_streamlit_draws_it(figure).to_json())
    _CHART(key=key, data={"figure": spec, "config": {**(config or {}), "responsive": True},
                          "src": f"component/{_FILES.name}/plotly.min.js"})
