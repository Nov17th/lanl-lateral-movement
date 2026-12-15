"""Tests for dashboard.live_chart: the chart that is drawn once and then changed in place."""
import unittest
from pathlib import Path
from unittest import mock

import plotly
import plotly.graph_objects as go

from dashboard import live_chart as lc


def figure():
    fig = go.Figure(go.Scatter(x=[1, 2, 3], y=[3, 1, 2], hovertext=["a", "b", "c"], hoverinfo="text"))
    fig.update_layout(template="plotly_white", height=320, font={"family": "Arial, sans-serif", "size": 13},
                      margin={"l": 20, "r": 20, "t": 30, "b": 44})
    return fig


class LiveChartTests(unittest.TestCase):
    def test_plotly_js_comes_from_the_installed_package(self):
        source = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
        copy = lc._plotly_js_folder() / "plotly.min.js"
        self.assertEqual(copy.stat().st_size, source.stat().st_size)

    def test_the_figure_goes_to_one_keyed_element(self):
        chart, files = mock.Mock(), mock.Mock()
        files.name = "dashboard.live_chart.live_chart_files"
        with mock.patch.object(lc, "_CHART", chart), mock.patch.object(lc, "_FILES", files):
            lc.live_chart(figure(), key="v5_chart", config={"displaylogo": False})
        kwargs = chart.call_args.kwargs
        self.assertEqual(kwargs["key"], "v5_chart")  # the key keeps one element across reruns
        data = kwargs["data"]
        self.assertEqual(data["figure"]["layout"]["height"], 320)
        self.assertEqual(data["figure"]["data"][0]["hovertext"], ["a", "b", "c"])
        self.assertEqual(data["config"], {"displaylogo": False, "responsive": True})
        self.assertEqual(data["src"], "component/dashboard.live_chart.live_chart_files/plotly.min.js")

    def test_without_streamlit_components_v2_it_is_st_plotly_chart(self):
        fig = figure()
        with mock.patch.object(lc, "_CHART", None), mock.patch.object(lc.st, "plotly_chart") as plotly_chart:
            lc.live_chart(fig, key="v5_chart", config={"displaylogo": False})
        plotly_chart.assert_called_once_with(fig, width="stretch", config={"displaylogo": False})

    def test_streamlit_defaults_fill_only_what_the_figure_leaves_open(self):
        fig = figure()
        drawn = lc.as_streamlit_draws_it(fig)
        template = drawn.layout.template.layout
        self.assertEqual(template.margin.pad, 8)  # as st.plotly_chart's theme puts it
        self.assertEqual(template.hoverlabel.font.family, '"Source Sans", sans-serif')
        self.assertEqual(drawn.layout.font.family, "Arial, sans-serif")  # set by the figure: kept
        self.assertEqual(drawn.layout.margin.l, 20)
        self.assertIsNone(fig.layout.template.layout.margin.pad)  # the figure passed in is not changed

    def test_theme_colour(self):
        self.assertEqual(lc._rgba("#172033", 0.7), "rgba(23, 32, 51, 0.7)")
        self.assertEqual(lc._rgba(None, 0.2), "rgba(49, 51, 63, 0.2)")  # Streamlit's default text colour


if __name__ == "__main__":
    unittest.main()
