"""Tests for the process tab (dashboard/views/process_tab.py), invented data only: the figure and title, and the tab
run as V4 runs it (render_for_entity) with Streamlit's AppTest. The tab uses the dashboard clock and V5's alert timing
from main; until this branch is merged there, these tests are skipped."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

try:
    import analysis.spread  # noqa: F401
    import dashboard.clock  # noqa: F401
    import dashboard.spread_data  # noqa: F401
except ImportError as exc:   # on this branch alone
    raise unittest.SkipTest(f"{exc.name} is on main") from exc

from streamlit.testing.v1 import AppTest  # noqa: E402

from dashboard.process_data import HostActivity, relative_clock  # noqa: E402
from dashboard.views.process_tab import LANE, build_figure, finding, focus_range, render_for_entity  # noqa: E402
from tests.test_process_data import make_store  # noqa: E402

D2, END2 = 86400, 2 * 86400


def _activity(n_local=2, n_other=3, t_hi=END2):
    rows = []
    for i in range(n_local + n_other):
        t = 90000 + 60 * i
        rows.append({"time": t, "proc": f"P_{i}", "accounts": "U_SYN@D", "host_age_days": 5,
                     "n_hosts_new_24h": 1 if i < n_local else 500, "hosts_by_now": 3,
                     "category": "local" if i < n_local else "widespread",
                     "logon_time": t - 30 if i == 0 else None, "logon_users": "U_SYN@D" if i == 0 else None,
                     "logon_sources": "C_SYN_S" if i == 0 else None, "n_logons_before": 1 if i == 0 else 0})
    ns = pd.DataFrame(rows, columns=["time", "proc", "accounts", "host_age_days", "n_hosts_new_24h", "hosts_by_now",
                                     "category", "logon_time", "logon_users", "logon_sources", "n_logons_before"])
    ns["secs_after_logon"] = (ns["time"] - ns["logon_time"]).astype("Int64")
    ns = pd.concat([ns, relative_clock(ns["time"])], axis=1) if len(ns) else \
        ns.assign(day=pd.Series(dtype="int64"), clock=pd.Series(dtype="object"))   # as host_activity does
    return HostActivity("C_SYN_X", D2 + 1, t_hi, t_hi, [2], 100, 10, 5, 5, ns, ns.iloc[:0])


class ProcessTabFigureTests(unittest.TestCase):
    def test_rows_lane_and_trace_names(self):
        fig, hidden = build_figure(_activity())
        assert hidden == 0
        assert list(fig.layout.yaxis.categoryarray)[0] == LANE
        names = [t.name for t in fig.data]
        assert names == ["Last logon before a new process", "New here, not widespread",
                         "New here, but widespread or during host warm-up"]


    def test_local_rows_are_kept_first_when_capped(self):
        fig, hidden = build_figure(_activity(n_local=3, n_other=10), max_rows=5)
        assert hidden == 8
        drawn = list(fig.layout.yaxis.categoryarray)[1:]
        assert drawn[:3] == ["P_0", "P_1", "P_2"] and len(drawn) == 5


    def test_rare_rows_on_top_though_warm_up_came_first(self):
        a = _activity(n_local=2, n_other=3)
        ns = a.new_starts
        other = ns["category"] != "local"
        ns.loc[other, "time"] = [D2 + 10, D2 + 20, D2 + 30]                 # warm-up at the start of the period
        ns.loc[other, "category"] = "warmup"
        fig, _ = build_figure(a)
        assert list(fig.layout.yaxis.categoryarray) == [LANE, "P_0", "P_1", "P_2", "P_3", "P_4"]
        marks = [t for t in fig.data if t.name != "Last logon before a new process"]
        assert all(t.cliponaxis is False for t in marks)                    # a mark at the axis end is drawn whole
        fig, hidden = build_figure(a, x_range=(89000, 91000))
        assert all(t.cliponaxis is True for t in fig.data if t.name != "Last logon before a new process")
        assert list(fig.layout.yaxis.categoryarray) == [LANE, "P_0", "P_1"] and hidden == 3   # warm-up: not in it


    def test_focus_time_only_inside_the_period(self):
        fig, _ = build_figure(_activity(), focus_time=90010)
        assert len(fig.layout.shapes) == 1
        fig, _ = build_figure(_activity(), focus_time=10)
        assert len(fig.layout.shapes) == 0


    def test_lane_hidden_without_logons_and_axis_covers_the_period(self):
        a = _activity()
        a.new_starts["logon_time"] = None
        fig, _ = build_figure(a)
        assert LANE not in list(fig.layout.yaxis.categoryarray)
        lo, hi = fig.layout.xaxis.range
        assert str(lo).startswith("2000-01-02 00:00:00") and str(hi).startswith("2000-01-02 23:59:59")  # day 2


    def test_axis_and_alert_line_stop_at_the_clock(self):
        a = _activity(t_hi=D2 + 12 * 3600)                                 # clock at day 2 12:00
        fig, _ = build_figure(a, focus_time=D2 + 13 * 3600)               # an alert after the clock: no line
        assert len(fig.layout.shapes) == 0
        assert str(fig.layout.xaxis.range[1]).startswith("2000-01-02 11:59:59")


    def test_finding_names_the_logon_followed_by_the_new_processes(self):
        title, sub = finding(_activity())
        # P_0 is the only rare process tied to a logon (30 s before it)
        assert title.startswith("1 process never run on C_SYN_X before started within 1 min after U_SYN@D logged on "
                                "from C_SYN_S (day 2 00:59)")   # logon 30 s before 01:00
        assert title.endswith("; 1 more at other times")                     # P_1, rare, with no logon before
        assert "new here and rare: 2" in sub and "widespread or in warm-up: 3" in sub and "▼" in sub
        a = _activity()
        a.new_starts["logon_time"] = None
        assert "none within 10 min after a remote logon" in finding(a)[0]
        empty = _activity(n_local=0, n_other=0)
        assert finding(empty)[0].startswith("Nothing new started on C_SYN_X from day 2 00:00 to end of day 2")


    def test_zoom_to_the_new_processes_and_band_or_note_for_the_flagged_hour(self):
        a = _activity()                                     # rare at 90000 and 90060, widespread at 90120..90240
        lo, hi = focus_range(a)
        assert lo == 90000 - 30 - 120 and hi == 90060 + 120                    # the rare ones, from the logon before
        fig, _ = build_figure(a, focus_time=89000, x_range=(lo, hi))
        assert len(fig.layout.shapes) == 0                                    # the hour covers the whole zoom: no band
        assert "All in the flagged hour" in fig.layout.annotations[0].text
        assert fig.layout.xaxis.tickformat == "%H:%M" and "day 2" in fig.layout.xaxis.title.text
        a.new_starts.loc[a.new_starts.index[-1], "time"] = 170000             # a widespread one late: same zoom
        assert focus_range(a) == (lo, hi)
        a.new_starts.loc[a.new_starts.index[1], "time"] = 170000              # a rare one late: spread, no zoom
        assert focus_range(a) is None
        assert focus_range(_activity(n_local=0)) is None                      # nothing rare: nothing to zoom to


def _v4_tab():
    """V4's call, with the entity and days V4 would pass; the clock at the end of day 2."""
    import streamlit as st

    from dashboard.views.process_tab import render_for_entity
    render_for_entity(st.session_state["kind"], st.session_state["entity"], 2, 2, now=2 * 86400)


class ProcessTabInV4Tests(unittest.TestCase):
    """The tab as V4 runs it, on the invented tables of test_process_data."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        make_store(Path(cls._dir.name)).con.close()

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_DATA": self._dir.name}))

    def _run(self, kind, entity):
        at = AppTest.from_function(_v4_tab, default_timeout=30)
        at.session_state["kind"], at.session_state["entity"] = kind, entity
        return at.run()

    def test_host_profile_shows_that_host(self):
        at = self._run("host", "C_SYN_X")
        assert not at.exception and len(at.selectbox) == 0
        assert any("never run on C_SYN_X before" in m.value for m in at.markdown)

    def test_user_profile_lists_its_hosts_most_followed_first(self):
        at = self._run("user", "U_SYN_1@D")
        assert not at.exception
        assert at.selectbox[0].options == ["C_SYN_Y", "C_SYN_X"] and at.selectbox[0].value == "C_SYN_Y"
        assert any("logged on remotely to 2 hosts" in c.value for c in at.caption)

    def test_another_account_starts_from_its_own_first_host(self):
        at = self._run("user", "U_SYN_1@D")
        at.selectbox[0].set_value("C_SYN_X").run()                 # the analyst picks the second host
        assert at.selectbox[0].value == "C_SYN_X"
        at.session_state["entity"] = "U_SYN_2@D"                   # another account: only C_SYN_X
        at.run()
        assert at.selectbox[0].options == ["C_SYN_X"]
        at.session_state["entity"] = "U_SYN_1@D"                   # back: its own first host, not the last pick
        at.run()
        assert at.selectbox[0].value == "C_SYN_Y"
        at.session_state["entity"] = "U_SYN_3@D"                   # logged on on day 1 only
        at.run()
        assert not at.exception and len(at.selectbox) == 0
        assert any("made no remote logon" in i.value for i in at.info)

    def test_unknown_kind_is_an_error(self):
        with self.assertRaises(ValueError):
            render_for_entity("process", "P_A", 2, 2, now=2 * 86400)


if __name__ == "__main__":
    unittest.main()
