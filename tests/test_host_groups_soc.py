"""V6 with the SOC replay (docs/soc-loop.md), on the tiny network of test_group_data: the spread without the logons the
SOC's cut-offs blocked, the hosts it keeps isolated marked in the matrix, the table and the line over the matrix (V5's
words, spread_data.soc_words), and the view as the shell opens it (Streamlit's AppTest) with a run in place of the
replay, from an alert or from V5's start (spread_graph.choose_start).
Run from the repo root: python -m unittest tests.test_host_groups_soc"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.group_data import GroupStore, assemble, group_table
from dashboard.investigation import InvestigationContext
from dashboard.page_text import LOCK
from dashboard.views.host_groups import build_figure, groups_table, legend_html, soc_status
from tests.test_group_data import RAISED, T0, T_ALERT, H, _write

DAY = 86400
# u2's reset blocks its logon S -> C (T0 + 2 h + 200 s); A isolated from just after it was reached blocks u3's logon
# A -> D (T0 + 3 h), so D drops out; A stays isolated past the alert. An eradicated logon goes for good: u1's S -> B.
ACTIONS = [("X1-1", "X1", soc.RESET_ACCOUNT, "u2", T0 + 2 * H, T0 + 3 * H),
           ("X1-2", "X1", soc.ISOLATE_HOST, "A", T0 + 2 * H + 50, T0 + 2 * H + 50 + DAY)]
ERADICATED = [(T0 + 2 * H + 100, "u1", "S", "B", "X1-1")]


def make_run(actions=ACTIONS, eradicated=(), mode=soc.AUTO):
    return soc.SocRun("test", pd.DataFrame(columns=soc.COLUMNS["alerts"]),
                      pd.DataFrame(list(actions), columns=soc.COLUMNS["actions"]),
                      pd.DataFrame(list(eradicated), columns=soc.COLUMNS["eradicated"]),
                      pd.DataFrame(columns=soc.COLUMNS["confirmed"]), mode)


class SpreadWithTheSocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.roots = _write(Path(cls._dir.name) / "data", Path(cls._dir.name) / "out")
        cls.store = GroupStore(*cls.roots)

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls._dir.cleanup()

    def test_blocked_logons_are_left_out(self):
        without = self.store.spread("host", "S", T_ALERT, RAISED)
        assert sorted(without.hosts["host"]) == ["A", "B", "C", "D"]
        sp = self.store.spread("host", "S", T_ALERT, RAISED, run=make_run())
        assert sorted(sp.hosts["host"]) == ["A", "B"]          # C: u2 reset; D: reached from A while A is isolated
        assert "u2" not in sp.accounts and "u3" not in sp.accounts
        sp = self.store.spread("host", "S", T_ALERT, RAISED, run=make_run(actions=(), eradicated=ERADICATED))
        assert sorted(sp.hosts["host"]) == ["A", "C", "D"]      # an eradicated logon is gone too

    def test_isolated_hosts_are_marked_at_the_clock(self):
        sp = self.store.spread("host", "S", T_ALERT, RAISED, run=make_run())
        h = sp.hosts.set_index("host")
        assert h.loc["A", "isolated_until"] == T0 + 2 * H + 50 + DAY and pd.isna(h.loc["B", "isolated_until"])
        m = sp.matrix.set_index(["account", "column"])
        assert m.loc[("u1", "G001"), "n_isolated"] == 1
        gt = self.store.group_table(sp).set_index("column")
        assert gt.loc["G001", "isolated_now"] == 1
        # a day later A is back: nothing is isolated, though the logons blocked meanwhile stay out
        later = self.store.spread("host", "S", T_ALERT, T0 + 2 * H + 51 + DAY, run=make_run())
        assert later.hosts["isolated_until"].isna().all() and "D" not in set(later.hosts["host"])

    def test_without_a_run_nothing_changes(self):
        a = self.store.spread("host", "S", T_ALERT, RAISED)
        b = self.store.spread("host", "S", T_ALERT, RAISED, run=make_run(actions=()))
        pd.testing.assert_frame_equal(a.hosts, b.hosts)
        assert a.hosts["isolated_until"].isna().all() and a.matrix["n_isolated"].eq(0).all()


class ViewPartsTests(unittest.TestCase):
    def setUp(self):
        hg = pd.DataFrame({"host": ["A", "B", "C"], "role": ["workstation"] * 3, "kind": ["group"] * 3,
                           "group_id": ["G001"] * 3, "group_size": [5] * 3})
        reached = pd.DataFrame({"host": ["A", "B", "C"], "t": [T0 + 10, T0 + 20, T0 + 30], "hop": [1, 1, 1],
                                "via_user": ["u1", "u1", "u2"], "via_host": ["S"] * 3})
        self.sp = assemble("S", T0, reached, hg, now=RAISED, isolated={"A": RAISED + H, "S": RAISED + 2 * H})
        self.gt = group_table(self.sp, pd.DataFrame({"group_id": ["G001"], "n_hosts": [5]}))

    def test_matrix_boxes_the_cells_with_isolated_hosts(self):
        fig, _, _ = build_figure(self.sp, {"G001": 5})
        box = [t for t in fig.data if t.name == "Isolated now"]
        assert len(box) == 1 and len(box[0].x) == 1                     # u1's cell only: A is isolated, C is not
        assert "keeps 1 of the 2 hosts isolated now" in box[0].hovertext[0]
        assert "isolated now by the SOC" in legend_html(False, False, True)
        assert "isolated now" not in legend_html(False, False, False)

    def test_table_counts_them_while_the_replay_runs(self):
        assert "Isolated now" not in groups_table(self.gt)
        t = groups_table(self.gt, soc_on=True)
        assert t["Isolated now"].tolist() == [f"{LOCK} 1"]

    def test_soc_line_names_the_cut_offs_in_force_and_lifted(self):
        outside = ("Z", "X", soc.RESET_ACCOUNT, "u9", RAISED - H, RAISED + H)       # an account outside this spread
        line = soc_status(make_run(actions=[
            ("X", "X", soc.ISOLATE_HOST, "S", RAISED - H, RAISED + 2 * H),             # the start, isolated now
            ("Y", "X", soc.RESET_ACCOUNT, "u2", T0 + H, T0 + 2 * H),                  # lifted since the spread's start
            ("W", "X", soc.ISOLATE_HOST, "A", T0 - 2 * H, T0 - H),                    # lifted before it: not named
            outside]), self.sp, RAISED)
        assert "the automatic team" in line and f"isolated now {LOCK} <b>S</b> until" in line
        assert "; earlier, <b>u2</b> reset from day 11 01:00 to day 11 02:00." in line
        assert "u9" not in line and "<b>A</b>" not in line
        assert "leaves out the logons" not in line                       # V5's line names the cut-offs instead
        assert "nothing in this spread has been cut off." in soc_status(make_run(actions=[outside]), self.sp, RAISED)
        quiet = soc_status(make_run(actions=(), mode=soc.MANUAL), self.sp, RAISED)
        assert "you, on duty" in quiet and "nothing cut off yet." in quiet


def _v6_page():
    from dashboard.views import host_groups
    host_groups.render()


class V6WithTheReplayTests(unittest.TestCase):
    """V6 as the shell opens it from an alert, with make_run() standing in for the replay of the session."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.data, cls.out = _write(Path(cls._dir.name) / "data", Path(cls._dir.name) / "out")

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_DATA": str(self.data), "LANL_OUT": str(self.out)}))
        self.enterContext(mock.patch.object(sr, "missing_inputs", return_value=[]))
        self.enterContext(mock.patch.object(sr, "run_for", return_value=make_run()))

    def test_the_spread_without_the_blocked_logons(self):
        at = AppTest.from_function(_v6_page, default_timeout=30)
        at.session_state["investigation_context"] = InvestigationContext("host", "S", T_ALERT)
        at.session_state["clock_value"] = RAISED
        at.run()
        assert not at.exception
        assert any("the spread from S had reached 2 hosts" in m.value for m in at.markdown)
        assert any(f"isolated now {LOCK} <b>A</b> until" in m.value for m in at.markdown)
        assert any("Isolated now" in df.value.columns for df in at.dataframe)

    def test_v5s_start_live_from_day_1(self):
        at = AppTest.from_function(_v6_page, default_timeout=30)
        at.session_state["clock_in_shell"] = True     # the shell draws the clock, as V5's start test has it
        at.session_state["clock_value"] = RAISED
        at.run()
        assert at.selectbox(key="v6_start").value == "Custom"
        at.selectbox(key="v6_type").set_value("host").run()
        at.text_input(key="v6_seed_host").set_value("S").run()     # no curated edge table here: the name is typed
        assert not at.exception
        assert not [r for r in at.radio if r.key == "v6_manual_show"]   # Live is chosen in V5's row, once
        assert any("Spread from day 1 00:00 (the first second of the data)" in c.value for c in at.caption)
        # X, reached long before the 24 h an alert looks back, counts from day 1; C and D stay out (blocked)
        assert any("the spread from S had reached 3 hosts" in m.value for m in at.markdown)
        assert any(f"isolated now {LOCK} <b>A</b> until" in m.value for m in at.markdown)

    def test_v5s_start_at_an_alert_needs_one(self):
        at = AppTest.from_function(_v6_page, default_timeout=30)
        at.session_state["clock_in_shell"] = True     # the shell draws the clock, as V5's start test has it
        at.session_state["clock_value"] = RAISED
        at.run()
        at.text_input(key="v6_seed_host").set_value("S").run()
        at.radio(key="v6_custom_show").set_value("When the alert was raised").run()
        assert not at.exception
        assert any("No alert on host S by" in i.value for i in at.info)   # the stand-in replay raised none


if __name__ == "__main__":
    unittest.main()
