"""The V4 process tab with the SOC replay (docs/soc-loop.md), on the invented tables of test_process_data: the logons
the SOC's cut-offs blocked are left out of every count and table, the host's or account's cut-offs in the period are
listed, named under the title and marked along the timeline, and the tab runs as V4 runs it (Streamlit's AppTest)
with a run in place of the replay.
Run from the repo root: python -m unittest tests.test_process_tab_soc"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.page_text import LOCK
from dashboard.process_data import _kept, cut_offs, resolve_context
from dashboard.views.process_tab import build_figure, soc_status
from tests.test_host_groups_soc import make_run
from tests.test_process_data import D1, D2, END2, make_store

# U_SYN_1's reset blocks its logon into X at D2 + 400 (the one followed by P_A), and only that one
RESET_U1 = ("R", "A1", soc.RESET_ACCOUNT, "U_SYN_1@D", D2 + 350, D2 + 450)
# X isolated blocks both of its logons on day 2 (D2 + 300 and D2 + 400)
ISOLATE_X = ("I", "A1", soc.ISOLATE_HOST, "C_SYN_X", D2 + 200, D2 + 800)


class ProcessDataWithTheSocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.store = make_store(Path(cls._dir.name))

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls._dir.cleanup()

    def test_a_reset_account_logon_is_left_out(self):
        base = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000)
        assert (base.n_logons_in, base.n_logons_blocked, len(base.logons_new)) == (2, 0, 1)
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, run=make_run([RESET_U1]))
        assert (a.n_logons_in, a.n_logons_done, a.n_logons_blocked) == (1, 1, 1)
        assert a.logons_new.empty                                       # the logon followed by P_A never happened
        p_a = a.new_starts.set_index("proc").loc["P_A"]
        assert pd.isna(p_a["logon_time"]) and p_a["n_logons_before"] == 0   # the process stays, untied to a logon
        assert list(a.new_starts["proc"]) == list(base.new_starts["proc"])  # processes are not removed

    def test_an_isolated_host_and_an_eradicated_logon(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, run=make_run([ISOLATE_X]))
        assert (a.n_logons_in, a.n_logons_blocked) == (0, 2)
        gone = ("E", "U_SYN_3@D", "C_SYN_S3", "C_SYN_X")                # day 1's logon, removed for good
        a = self.store.host_activity("C_SYN_X", D1 + 1, END2,
                                     run=make_run((), [(D1 + 86350, *gone[1:], "A1-1")]))
        assert (a.n_logons_in, a.n_logons_blocked) == (2, 1)
        assert pd.isna(a.new_starts.set_index("proc").loc["P_D", "logon_time"])   # its logon was the eradicated one

    def test_an_account_is_not_new_here_after_a_blocked_logon(self):
        """U_SYN_1's first program on X followed its logon at D2 + 400; the reset blocked that logon, so in the replay's
        world it ran a program on X with no logon before it: not an account new here."""
        assert len(self.store.host_activity("C_SYN_X", D2 + 1, END2).account_firsts) == 1
        assert self.store.host_activity("C_SYN_X", D2 + 1, END2, run=make_run([RESET_U1])).account_firsts.empty
        assert self.store.account_firsts("U_SYN_1@D", 1, END2, run=make_run([RESET_U1])).empty
        assert len(self.store.account_firsts("U_SYN_1@D", 1, END2, run=make_run([ISOLATE_X]))) == 0

    def test_an_accounts_hosts_and_its_alert(self):
        d = self.store.user_destinations("U_SYN_1@D", D2 + 1, D2 + 3600, run=make_run([RESET_U1]))
        assert list(d["dst_comp"]) == ["C_SYN_Y"]                       # its only logon into X was blocked
        assert resolve_context(self.store, "user", "U_SYN_1@D", D2 + 1, run=make_run([RESET_U1])) == \
            ("C_SYN_Y", ["C_SYN_Y"], 2)

    def test_the_lookup_marks_what_blocked_sql_marks(self):
        """_kept runs soc_state.blocked_sql only on the logons it can mark, then looks each logon up: on every logon of
        the fixture it agrees with blocked_sql run on all of them."""
        isolate_s1 = ("S", "A1", soc.ISOLATE_HOST, "C_SYN_S1", D2 + 450, D2 + 3600)   # as the source of a logon
        run = make_run([RESET_U1, ISOLATE_X, isolate_s1], [(D1 + 86350, "U_SYN_3@D", "C_SYN_S3", "C_SYN_X", "A1-1")])
        cur = self.store.con.cursor()
        try:
            kept = _kept(cur, run, "lp", 1, 2)
            fast = cur.execute(f"SELECT time, src_user, src_comp, dst_comp, {kept} AS kept FROM logon_proc lp "
                               "ORDER BY ALL").df()
            slow = cur.execute(f"SELECT time, src_user, src_comp, dst_comp, NOT ({soc.blocked_sql('lp')}) AS kept "
                               "FROM logon_proc lp ORDER BY ALL").df()
        finally:
            cur.close()
        pd.testing.assert_frame_equal(fast, slow)
        # blocked: the eradicated one, both into X while isolated (one also by U_SYN_1 reset), both from S1 isolated
        assert fast["kept"].tolist().count(False) == 5

    def test_no_cut_off_changes_nothing(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000)
        b = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, run=make_run(()))
        pd.testing.assert_frame_equal(a.new_starts, b.new_starts)
        assert (a.n_logons_in, a.n_logons_blocked) == (b.n_logons_in, b.n_logons_blocked)

    def test_cut_offs_in_the_period_as_known_at_now(self):
        other = ("O", "A1", soc.ISOLATE_HOST, "C_SYN_Y", D2 + 200, D2 + 800)
        later = ("L", "A2", soc.ISOLATE_HOST, "C_SYN_X", D2 + 5000, D2 + 9000)
        run = make_run([ISOLATE_X, RESET_U1, other, later])
        c = cut_offs(run, D2 + 2000, D2 + 1, D2 + 2000, "C_SYN_X", "U_SYN_1@D")
        assert c["target"].tolist() == ["C_SYN_X", "U_SYN_1@D"]         # not Y; not one taken after now
        assert c["state"].tolist() == [soc.LIFTED, soc.LIFTED]
        assert cut_offs(run, D2 + 300, D2 + 1, D2 + 300, "C_SYN_X")["state"].tolist() == [soc.IN_FORCE]
        assert cut_offs(run, END2, D2 + 900, END2, "C_SYN_X")["target"].tolist() == ["C_SYN_X"]   # only the later one
        assert cut_offs(None, END2, 1, END2, "C_SYN_X").empty


class ViewPartsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.store = make_store(Path(cls._dir.name))

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls._dir.cleanup()

    def test_timeline_marks_each_cut_off_while_it_held(self):
        run = make_run([ISOLATE_X])
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, run=run)
        cuts = cut_offs(run, D2 + 2000, D2 + 1, D2 + 2000, "C_SYN_X")
        plain, _ = build_figure(a)
        fig, _ = build_figure(a, cuts=cuts)
        assert len(fig.layout.shapes) == len(plain.layout.shapes) + 2   # the bar along the top and where it began
        assert any(f"{LOCK} C_SYN_X isolated" in n.text for n in fig.layout.annotations)
        outside, _ = build_figure(a, cuts=cuts, x_range=(D2 + 900, D2 + 2000))   # zoomed past it: nothing drawn
        assert len(outside.layout.shapes) == len(plain.layout.shapes)

    def test_soc_line_says_from_when_to_when_and_what_is_left_out(self):
        run = make_run([ISOLATE_X], mode=soc.MANUAL)
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, run=run)
        line = soc_status(run, a, cut_offs(run, D2 + 2000, D2 + 1, D2 + 2000, "C_SYN_X"))
        assert "you, on duty" in line and f"{LOCK} <b>C_SYN_X</b> isolated from day 2 00:03 to day 2 00:13" in line
        assert "leaves out the 2 logons into C_SYN_X" in line
        now = soc_status(run, a, cut_offs(run, D2 + 300, D2 + 1, D2 + 300, "C_SYN_X"))
        assert "isolated since day 2 00:03, until day 2 00:13" in now
        none = soc_status(run, self.store.host_activity("C_SYN_Y", D2 + 1, D2 + 2000, run=run),
                          cut_offs(run, D2 + 2000, D2 + 1, D2 + 2000, "C_SYN_Y", "U_SYN_1@D"), "U_SYN_1@D")
        assert "C_SYN_Y was not isolated nor U_SYN_1@D reset in this period" in none
        assert "blocked no logon into C_SYN_Y" in none


def _v4_tab():
    import streamlit as st

    from dashboard.views.process_tab import render_for_entity
    render_for_entity(st.session_state["kind"], st.session_state["entity"], 2, 2, now=2 * 86400)


class ProcessTabWithTheReplayTests(unittest.TestCase):
    """The tab as V4 runs it, with a run standing in for the session's replay."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        make_store(Path(cls._dir.name)).con.close()

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_DATA": self._dir.name, "LANL_OUT": self._dir.name}))
        self.enterContext(mock.patch.object(sr, "missing_inputs", return_value=[]))
        self.enterContext(mock.patch.object(sr, "run_for", return_value=make_run([RESET_U1, ISOLATE_X])))

    def _run(self, kind, entity):
        at = AppTest.from_function(_v4_tab, default_timeout=30)
        at.session_state["kind"], at.session_state["entity"] = kind, entity
        return at.run()

    def test_host_profile_names_the_isolation(self):
        at = self._run("host", "C_SYN_X")
        assert not at.exception
        assert any(f"{LOCK} <b>C_SYN_X</b> isolated from day 2 00:03" in m.value for m in at.markdown)
        assert any("leaves out the 2 logons into C_SYN_X" in m.value for m in at.markdown)

    def test_user_profile_names_the_reset_and_drops_its_blocked_host(self):
        at = self._run("user", "U_SYN_1@D")
        assert not at.exception
        assert at.selectbox[0].options == ["C_SYN_Y"]                   # its logon into X was blocked
        assert any(f"{LOCK} <b>U_SYN_1@D</b> reset from day 2 00:05" in m.value for m in at.markdown)


if __name__ == "__main__":
    unittest.main()
