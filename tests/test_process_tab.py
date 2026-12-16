"""Tests for the process tab figure (dashboard/views/process_tab.py), invented data only. The tab uses the dashboard
clock and V5's alert timing from main; until this branch is merged there, these tests are skipped."""
import pandas as pd
import pytest

for _mod in ("analysis.spread", "dashboard.spread_data", "dashboard.clock"):
    pytest.importorskip(_mod, reason=f"{_mod} is on main")

from dashboard.process_data import HostActivity, relative_clock  # noqa: E402
from dashboard.views.process_tab import LANE, build_figure, finding, focus_range  # noqa: E402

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


def test_axis_and_alert_line_stop_at_the_clock():
    a = _activity(t_hi=D2 + 12 * 3600)                                 # clock at day 2 12:00
    fig, _ = build_figure(a, focus_time=D2 + 13 * 3600)               # an alert after the clock: no line
    assert len(fig.layout.shapes) == 0
    assert str(fig.layout.xaxis.range[1]).startswith("2000-01-02 11:59:59")


def test_finding_names_the_logon_followed_by_the_new_processes():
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


def test_zoom_to_the_new_processes_and_band_or_note_for_the_flagged_hour():
    a = _activity()                                                       # new processes at 90000..90240, one day
    lo, hi = focus_range(a)
    assert lo == 90000 - 30 - 120 and hi == 90240 + 120                    # from the logon before, with room
    fig, _ = build_figure(a, focus_time=89000, x_range=(lo, hi))
    assert len(fig.layout.shapes) == 0                                    # the hour covers the whole zoom: no band
    assert "All in the flagged hour" in fig.layout.annotations[0].text
    assert fig.layout.xaxis.tickformat == "%H:%M" and "day 2" in fig.layout.xaxis.title.text
    a.new_starts.loc[a.new_starts.index[-1], "time"] = 170000             # spread over the day: no zoom
    assert focus_range(a) is None
