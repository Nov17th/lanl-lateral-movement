"""Tests for dashboard.live_chart: the chart that is drawn once and then changed in place."""
import unittest
from pathlib import Path
from unittest import mock

import plotly
import plotly.graph_objects as go

from dashboard import follow_row as fr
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
        self.assertEqual(kwargs["height"], 320)
        data = kwargs["data"]
        self.assertEqual(data["figure"]["layout"]["height"], 320)
        self.assertEqual(data["figure"]["data"][0]["hovertext"], ["a", "b", "c"])
        self.assertEqual(data["config"], {"displaylogo": False, "responsive": True})
        self.assertEqual(data["src"], "component/dashboard.live_chart.live_chart_files/plotly.min.js")

    def test_default_height_reserves_space_for_plotly_and_following_content(self):
        fig = figure()
        fig.update_layout(height=None)
        with mock.patch.object(lc, "_CHART") as chart:
            lc.live_chart(fig, key="v1_hour_profile")
        kwargs = chart.call_args.kwargs
        self.assertEqual(kwargs["height"], 450)
        self.assertEqual(kwargs["data"]["figure"]["layout"]["height"], 450)
        self.assertIsNone(fig.layout.height)

    def test_a_click_reaches_python_and_a_new_token_makes_a_trace_pulse(self):
        chart, files, clicked = mock.Mock(), mock.Mock(), mock.Mock()
        files.name = "files"
        with mock.patch.object(lc, "_CHART", chart), mock.patch.object(lc, "_FILES", files):
            reveal = {"selector": ".st-key-v5_status", "skip": ["C17693"]}
            lc.live_chart(figure(), key="v5_chart", on_click=clicked, flash={"token": 2, "trace": "picked"},
                          reveal=reveal)
            kwargs = chart.call_args.kwargs
            self.assertEqual(kwargs["data"]["flash"], {"token": 2, "trace": "picked"})
            self.assertEqual(kwargs["data"]["reveal"], reveal)
            self.assertEqual(kwargs["data"]["fresh"], [])  # nothing to fade in unless asked
            with mock.patch.object(lc.st, "session_state", {"v5_chart": {"clicked": "C1000"}}):
                kwargs["on_clicked_change"]()
            clicked.assert_called_once_with("C1000")
            lc.live_chart(figure(), key="v5_strip")
            self.assertNotIn("on_clicked_change", chart.call_args.kwargs)  # no click handler asked for: none set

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


class FollowRowTests(unittest.TestCase):
    def test_the_row_to_keep_in_view_goes_to_one_keyed_element(self):
        follow = mock.Mock()
        with mock.patch.object(fr, "_FOLLOW", follow):
            fr.follow_row(".st-key-v5_accounts_3", 7, key="v5_follow_accounts")
            fr.follow_row(".st-key-v5_hosts_3", -1, key="v5_follow_hosts", trace={"row": 12, "token": 2})
        first, second = (call.kwargs for call in follow.call_args_list)
        self.assertEqual(first["key"], "v5_follow_accounts")
        self.assertEqual(first["data"], {"selector": ".st-key-v5_accounts_3", "row": 7, "trace": None})
        self.assertEqual(second["data"]["trace"], {"row": 12, "token": 2})  # a row just let go, to show once


if __name__ == "__main__":
    unittest.main()
