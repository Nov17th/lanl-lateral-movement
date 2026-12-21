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

from dashboard.process_data import ACCOUNT_COLUMNS, ACCOUNT_LABELS, HostActivity, relative_clock  # noqa: E402
from dashboard.views.process_tab import (ACCOUNT_LANE, LANE, account_note, build_figure, finding,  # noqa: E402
                                         focus_range, render_for_entity)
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


def _with_accounts(a, rows):
    """Accounts new here, as ProcessStore.account_firsts gives them: (time, account, secs after its logon, category)."""
    f = pd.DataFrame([{"time": t, "comp": a.host, "account": u, "procs": "P_N", "logon_time": t - secs,
                       "logon_sources": "C_SYN_S9", "secs_after_logon": secs,
                       "host_age_days": 5 if cat == "account" else 1, "category": cat} for t, u, secs, cat in rows])
    a.account_firsts = pd.concat([f, relative_clock(f["time"])], axis=1)[ACCOUNT_COLUMNS]
    return a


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


    def test_accounts_new_here_get_a_lane_under_the_logons(self):
        a = _with_accounts(_activity(), [(90500, "U_NEW@D", 100, "account"), (D2 + 50, "U_OLD@D", 20, "warmup")])
        fig, hidden = build_figure(a)
        assert hidden == 0 and list(fig.layout.yaxis.categoryarray)[:3] == [LANE, ACCOUNT_LANE, "P_0"]
        marks = {t.name: t for t in fig.data}
        live, warm = marks[ACCOUNT_LABELS["account"]], marks[ACCOUNT_LABELS["warmup"]]
        assert list(live.text) == ["U_NEW@D"] and live.marker.symbol == "diamond"
        assert list(warm.text) == ["U_OLD@D"] and warm.marker.symbol == "diamond-open"   # gray, as warm-up processes
        assert warm.marker.color == marks["New here, but widespread or during host warm-up"].marker.color
        logons = marks["Last logon before a new process"]
        assert len(logons.x) == 3                                           # P_0's and the two accounts' logons
        assert any("first program of U_NEW@D here" in c[4] for c in logons.customdata)
        fig, _ = build_figure(a, x_range=(89000, 91000))                   # the warm-up account is outside the zoom
        assert [t.name for t in fig.data if t.name in ACCOUNT_LABELS.values()] == [ACCOUNT_LABELS["account"]]
        fig, _ = build_figure(_with_accounts(_activity(), [(D2 + 50, "U_OLD@D", 20, "warmup")]), x_range=(89000, 91000))
        assert ACCOUNT_LANE not in list(fig.layout.yaxis.categoryarray)    # no account in the zoom: no lane

    def test_finding_names_an_account_new_here(self):
        a = _with_accounts(_activity(), [(90500, "U_NEW@D", 100, "account"), (D2 + 50, "U_OLD@D", 20, "warmup")])
        title, sub = finding(a)
        assert title.startswith("1 process never run on C_SYN_X before started within 1 min after U_SYN@D")
        assert title.endswith("; U_NEW@D ran its first program on C_SYN_X within 2 min after it logged on from "
                              "C_SYN_S9 (day 2 01:06)")                     # logon 100 s before 01:08:19
        assert "account new here (its first program, within 10 min after its own logon): 1" in sub
        assert "the same during host warm-up: 1" in sub
        same = _with_accounts(_activity(), [(90000, "U_SYN@D", 30, "account")])   # after the logon the title names
        assert finding(same)[0] == ("1 process never run on C_SYN_X before started within 1 min after U_SYN@D logged "
                                    "on from C_SYN_S (day 2 00:59), and U_SYN@D had never run a program on C_SYN_X "
                                    "before; 1 more at other times")
        a.new_starts["logon_time"] = None                                   # no rare process tied to a logon
        assert finding(a)[0].startswith("U_NEW@D ran its first program on C_SYN_X within 2 min after it logged on "
                                        "from C_SYN_S9 (day 2 01:06); 2 processes never run on C_SYN_X before")
        empty = _with_accounts(_activity(n_local=0, n_other=0), [(90500, "U_NEW@D", 100, "account"),
                                                                 (90600, "U_TWO@D", 30, "account")])
        assert finding(empty)[0] == ("U_NEW@D ran its first program on C_SYN_X within 2 min after it logged on from "
                                     "C_SYN_S9 (day 2 01:06), and 1 more account the same way; no process new to "
                                     "C_SYN_X started from day 2 00:00 to end of day 2")
        warm_only = _with_accounts(_activity(n_local=0), [(D2 + 50, "U_OLD@D", 20, "warmup")])
        assert finding(warm_only)[0].startswith("No rare new process on C_SYN_X")   # warm-up: not in the title

    def test_zoom_covers_accounts_new_here_but_not_warm_up_ones(self):
        a = _with_accounts(_activity(), [(90500, "U_NEW@D", 100, "account")])
        lo, hi = focus_range(a)
        assert lo == 90000 - 30 - 120 and hi == 90500 + 120
        a = _with_accounts(_activity(), [(D2 + 50, "U_OLD@D", 20, "warmup")])
        assert focus_range(a) == (90000 - 30 - 120, 90060 + 120)            # as without it
        only = _with_accounts(_activity(n_local=0), [(90500, "U_NEW@D", 100, "account")])
        assert focus_range(only) == (90400 - 120, 90500 + 120)              # an account alone is a reason to zoom

    def test_account_note_for_a_tab_opened_for_an_account(self):
        f = _with_accounts(_activity(), [(D2 + 50, "C_SYN_A", 20, "warmup"), (90500, "C_SYN_B", 100, "warmup")])
        f = f.account_firsts.assign(comp=["C_SYN_A", "C_SYN_B"], account="U_SYN@D")
        assert account_note("U_SYN@D", f) == (
            "Account new here: U_SYN@D ran its first program on 2 hosts within 10 min after logging on to that host, "
            "all in their first 3 days of process data (warm-up); the latest on C_SYN_B (day 2 01:08).")
        f.loc[1, "category"] = "account"
        assert account_note("U_SYN@D", f) == (
            "Account new here: U_SYN@D ran its first program on C_SYN_B (day 2 01:08) within 10 min after logging on "
            "to that host. Also on 1 host in their first 3 days of process data (warm-up).")
        f["category"] = "account"
        assert account_note("U_SYN@D", f).startswith("Account new here: U_SYN@D ran its first program on C_SYN_B "
                                                     "(day 2 01:08) and C_SYN_A (day 2 00:00) within")   # latest first
        assert account_note("U_SYN@D", f.iloc[:0]) == "" and account_note("U_SYN@D", None) == ""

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

    def test_accounts_new_here_in_v4(self):
        """On the fixture, U_SYN_1 ran its first program on X 600 s after it logged on to X, in X's warm-up."""
        at = self._run("host", "C_SYN_X")
        assert [t.label for t in at.tabs] == ["Table: every new process", "Table: accounts new here",
                                             "How to read this tab"]
        assert any("the same during host warm-up: 1" in m.value for m in at.markdown)
        at = self._run("user", "U_SYN_1@D")
        assert any("Account new here: U_SYN_1@D ran its first program on 1 host within 10 min after logging on to "
                   "that host, all in their first 3 days of process data (warm-up); the latest on C_SYN_X (day 2 "
                   "00:16)." in c.value for c in at.caption)

    def test_without_the_first_run_table_v4_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            make_store(Path(d), first_runs=False).con.close()
            with mock.patch.dict(os.environ, {"LANL_DATA": d}):
                at = self._run("host", "C_SYN_X")
        assert not at.exception and len(at.tabs) == 2
        assert any("Accounts new here are not shown" in c.value for c in at.caption)

    def test_unknown_kind_is_an_error(self):
        with self.assertRaises(ValueError):
            render_for_entity("process", "P_A", 2, 2, now=2 * 86400)


if __name__ == "__main__":
    unittest.main()
