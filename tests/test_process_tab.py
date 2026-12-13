"""Tests for the process tab figure (dashboard/views/process_tab.py), invented data only."""
import pandas as pd

from dashboard.process_data import HostActivity, relative_clock
from dashboard.views.process_tab import LANE, build_figure


def _activity(n_local=2, n_other=3):
    rows = []
    for i in range(n_local + n_other):
        t = 90000 + 60 * i
        rows.append({"time": t, "proc": f"P_{i}", "accounts": "U_SYN@D", "host_age_days": 5,
                     "n_hosts_new_24h": 1 if i < n_local else 500, "hosts_ever": 3,
                     "category": "local" if i < n_local else "widespread",
                     "logon_time": t - 30 if i == 0 else None, "logon_users": "U_SYN@D" if i == 0 else None,
                     "logon_sources": "C_SYN_S" if i == 0 else None, "n_logons_before": 1 if i == 0 else 0})
    ns = pd.DataFrame(rows)
    ns["secs_after_logon"] = (ns["time"] - ns["logon_time"]).astype("Int64")
    ns = pd.concat([ns, relative_clock(ns["time"])], axis=1)
    return HostActivity("C_SYN_X", 2, 2, [2], 100, 10, 5, ns, ns.iloc[:0])


def test_rows_lane_and_trace_names():
    fig, hidden = build_figure(_activity())
    assert hidden == 0
    assert list(fig.layout.yaxis.categoryarray)[0] == LANE
    names = [t.name for t in fig.data]
    assert names == ["Last logon before a new process", "New here, not widespread",
                     "New here, but widespread or during host warm-up"]


def test_local_rows_are_kept_first_when_capped():
    fig, hidden = build_figure(_activity(n_local=3, n_other=10), max_rows=5)
    assert hidden == 8
    drawn = list(fig.layout.yaxis.categoryarray)[1:]
    assert {"P_0", "P_1", "P_2"} <= set(drawn) and len(drawn) == 5


def test_focus_time_only_inside_the_period():
    fig, _ = build_figure(_activity(), focus_time=90010)
    assert len(fig.layout.shapes) == 1
    fig, _ = build_figure(_activity(), focus_time=10)
    assert len(fig.layout.shapes) == 0


def test_lane_hidden_without_logons_and_axis_covers_the_period():
    a = _activity()
    a.new_starts["logon_time"] = None
    fig, _ = build_figure(a)
    assert LANE not in list(fig.layout.yaxis.categoryarray)
    lo, hi = fig.layout.xaxis.range
    assert str(lo).startswith("2000-01-02 00:00:00") and str(hi).startswith("2000-01-02 23:59:59")  # day 2
