"""V5 with the SOC replay: as the shell opens it (Streamlit's AppTest), on the invented world of test_soc_replay, the
custom start chosen from the hosts and accounts seen so far and the tree without the logons the SOC's cut-offs blocked;
then the parts that show the cut-offs (the locks, the strip's lines, the line over the tree and the lists' cells).
Run from the repo root: python -m unittest tests.test_spread_graph_soc"""
import dataclasses
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import duckdb
import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from analysis import soc_inputs
from analysis.spread import sql_path
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard import spread_data as sd
from dashboard.views import spread_graph
from dashboard.views.spread_graph import (CUT_BAR_Y, DOT_LOCK_PX, EVALUATION, HALO, LOCK_PX, NAME_CHAR_PX, ROOT_LOCK_PX,
                                          _cut_name_place, _matches, _name_widths, _soc_status, accounts_table,
                                          build_figure, check_table)
from tests.test_soc_replay import LOGONS, RED_TEAM, at, score_tables
from tests.test_spread_graph import LATER, H, layout, toy_nodes


def _write(out):
    logons = pd.DataFrame(LOGONS, columns=soc.EVENT_KEY).sort_values("time", ignore_index=True)
    logons.insert(1, "day", (logons["time"] - 1) // 86400 + 1)
    first = logons.groupby(["src_user", "dst_comp"])["time"].transform("min")
    (out / sr.REMOTE_LOGON).parent.mkdir(parents=True)
    logons.assign(is_new=logons["time"] == first).to_parquet(out / sr.REMOTE_LOGON)
    (out / "curated").mkdir()
    edge = logons.groupby(["src_user", "src_comp", "dst_comp"], as_index=False)["time"].min()
    edge.rename(columns={"time": "first_time"}).assign(is_local=False).to_parquet(out / "curated" / "edge.parquet")
    red_team = pd.DataFrame(RED_TEAM, columns=["time", "user", "src_comp", "dst_comp"])
    for day, g in red_team.groupby((red_team["time"] - 1) // 86400 + 1):
        (out / "redteam" / f"day={day}").mkdir(parents=True)
        g.to_parquet(out / "redteam" / f"day={day}" / "part.parquet")
    (out / "tv4").mkdir()
    for name, df in score_tables().items():
        df.to_parquet(out / "tv4" / f"{name}.parquet")
    with duckdb.connect() as con:
        con.execute(f"CREATE VIEW remote_logon AS SELECT * FROM '{sql_path(out / sr.REMOTE_LOGON)}'")
        con.execute(f"CREATE VIEW redteam AS SELECT * FROM read_parquet('{sql_path(out / 'redteam')}/day=*/*.parquet')")
        soc_inputs.build(con, out / sr.SOC_DIR)


def _v5_page():
    from dashboard.views import spread_graph
    spread_graph.render()


class V5CustomStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.out = Path(cls._dir.name)
        _write(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_OUT": str(self.out)}))

    def _open(self, now, mode=soc.MANUAL):
        page = AppTest.from_function(_v5_page, default_timeout=30)
        page.session_state["clock_in_shell"] = True
        page.session_state["clock_value"] = now
        page.session_state[sr.SCHEDULE_KEY] = ((0, 1),)
        page.session_state[sr.MODE_KEY] = mode
        return page.run()

    def _start(self, page, seed_type, seed, show=None):
        page.selectbox(key="v5_type").set_value(seed_type).run()
        page.selectbox(key=f"v5_seed_{seed_type}").set_value(seed).run()
        if show is not None:
            page.radio(key="v5_custom_show").set_value(show).run()
        self.assertFalse(page.exception)
        return page

    def _hosts(self, page, seed="C_RT"):
        table = next(d.value for d in page.dataframe if "Host" in d.value.columns)
        return set(table["Host"]) - {seed}

    def _notes(self, page):
        return " ".join(c.value for c in page.caption)

    def _status(self, page):
        """The SOC's line over the tree, without its markup."""
        line = next(c.value for c in page.caption if "<b>SOC (" in c.value)
        return re.sub("<[^>]+>", "", line)

    def test_opens_on_custom(self):
        page = AppTest.from_function(_v5_page, default_timeout=30)
        page.session_state["clock_in_shell"] = True
        page.session_state["clock_value"] = at(6, 10, 0)
        page.run()
        self.assertEqual(page.selectbox(key="v5_start").value, "Custom")
        self.assertEqual(page.info[0].value, "Choose the host to start from.")

    def test_the_list_holds_what_the_logs_have_shown_by_the_clock(self):
        page = self._open(at(5, 12, 0))
        self.assertFalse(page.exception)
        page.selectbox(key="v5_type").set_value("user").run()
        self.assertEqual(page.selectbox(key="v5_seed_user").options, ["U_BG1"])  # the rest log on from day 6
        self.assertIsNone(page.selectbox(key="v5_seed_user").value)  # nothing chosen for the user
        page.selectbox(key="v5_type").set_value("host").run()
        self.assertEqual(page.selectbox(key="v5_seed_host").options, ["C_W1", "C_W2"])

    def test_live_shows_everything_since_day_1_less_what_the_soc_blocked(self):
        on_duty = self._start(self._open(at(6, 10, 0)), "host", "C_RT")
        self.assertEqual(self._hosts(on_duty), {"C_T1", "C_T2", "C_W2"})  # nothing decided: nothing blocked
        self.assertIn("The data begins on day 1", self._notes(on_duty))
        # nothing cut off yet: nothing left out to say
        self.assertEqual(self._status(on_duty), "SOC (you, on duty): nothing cut off yet.")
        team = self._start(self._open(at(6, 10, 0), soc.AUTO), "host", "C_RT")
        self.assertEqual(self._hosts(team), {"C_T1", "C_T2"})  # C_RT isolated at 04:00: B5 never reached C_W2
        # C_RT's own alert (with U_RT's, since #12) resets U_RT3 as well, for RT4 an hour before (test_soc_replay)
        self.assertEqual(self._status(team), "SOC (the automatic team): isolated now 🔒 C_RT until day 7 04:00; "
                                             "earlier, U_RT reset from day 6 04:00 to day 6 05:00, "
                                             "U_RT3 reset from day 6 04:00 to day 6 05:00.")
        # how far the tree would have gone without the cut-offs is hindsight: shown only in an evaluation
        team.radio(key="v5_manual_color").set_value(EVALUATION).run()
        self.assertTrue(self._status(team).endswith(
            "Without the SOC's cut-offs, this tree would have reached 3 hosts by now."))  # as on duty
        # both back: still named, from when to when
        later = self._start(self._open(at(8, 10, 0), soc.AUTO), "host", "C_RT")
        self.assertTrue(self._status(later).startswith(  # the host first, then the accounts, the latest first
            "SOC (the automatic team): nothing in this tree is cut off now; earlier, C_RT isolated from day 6 04:00 "
            "to day 7 04:00, U_RT reset from day 6 04:00 to day 6 05:00, U_RT3 reset from day 6 04:00 to day 6 05:00"))
        table = next(d.value for d in team.dataframe if "Host" in d.value.columns).set_index("Host")
        self.assertEqual(table.loc["C_RT", "Isolated until"], "🔒 day 7 04:00")
        # no alert: the start is not called one
        self.assertEqual(tuple(table.loc["C_RT", ["Group", "Why"]]),
                         ("◆ Start", "the tree starts here, when the data begins"))
        self.assertIn("since the data began (day 1)", " ".join(m.value for m in team.markdown))

    def test_an_alert_is_chosen_from_the_replays_list(self):
        for mode, status in ((soc.MANUAL, soc.OPEN), (soc.AUTO, soc.MALICIOUS)):
            page = self._start(self._open(at(6, 10, 0), mode), "user", "U_RT", "When the alert was raised")
            alert = page.selectbox(key="v5_alert_user")
            self.assertEqual((alert.options, alert.value), ([f"raised day 6 03:00, {status}"], at(6, 3, 0)))
            self.assertEqual(self._hosts(page, "U_RT"), {"C_T1"})  # the tree as at 03:00: RT1 only
            self.assertIn("keeps the moment the alert was raised", self._notes(page))

    def test_a_typed_name_stands_for_the_names_it_matches(self):
        # AppTest can only pick a listed name, so what is typed and taken with Enter is tested on its own
        hosts = ["C_W1", "C_W2", "C_X10"]
        self.assertEqual(_matches("C_W1", hosts), ["C_W1"])
        self.assertEqual(_matches(" c_w1", hosts), ["C_W1"])  # Enter takes "Add: c_w1" over C_W1
        self.assertEqual(_matches("10", hosts), ["C_X10"])  # the one name holding it
        self.assertEqual(_matches("W", hosts), ["C_W1", "C_W2"])  # more than one: to pick from the list
        self.assertEqual(_matches("C_NONE", hosts), [])

    def test_a_typed_name_is_put_back_as_the_listed_one(self):
        # so the box shows the listed name and the list marks it when opened again; AppTest cannot type, so the
        # search's on_change is called as Streamlit calls it, on a session state of its own
        state = {"v5_seed_host": "c_w1"}
        with mock.patch.object(spread_graph.st, "session_state", state), \
                mock.patch.object(spread_graph, "_inventory", return_value=["C_W1", "C_W2"]):
            spread_graph._take_listed("v5_seed_host", "root", "host")
            self.assertEqual(state["v5_seed_host"], "C_W1")
            state["v5_seed_host"] = "C_W"  # two names hold it: left as typed, for the page to say so
            spread_graph._take_listed("v5_seed_host", "root", "host")
            self.assertEqual(state["v5_seed_host"], "C_W")

    def test_before_any_logon_the_clock_is_to_move_on(self):
        page = self._open(at(1, 0, 0))  # the clock at day 1 00:00 knows no logon
        self.assertTrue(page.selectbox(key="v5_seed_host").disabled)
        self.assertEqual(page.info[0].value, "No logon is known yet at day 1 00:00. Move the clock on to search the "
                                             "hosts seen by then.")

    def test_v6_shares_the_start_under_its_own_keys(self):
        def page():
            import os
            import streamlit as st
            from dashboard.views import spread_graph
            start = spread_graph.choose_start(os.environ["LANL_OUT"], "v6")
            if start is not None:
                st.write(repr(start[:5]))
        app = AppTest.from_function(page, default_timeout=30)
        app.session_state["clock_in_shell"] = True
        app.session_state["clock_value"] = at(6, 10, 0)
        app.run()
        self.assertEqual(app.selectbox(key="v6_start").value, "Custom")
        app.selectbox(key="v6_type").set_value("host").run()
        app.selectbox(key="v6_seed_host").set_value("C_RT").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.markdown[-1].value, "('host', 'C_RT', None, 'step', 'Live')")  # live from day 1

    def test_no_alert_to_choose(self):
        page = self._start(self._open(at(6, 10, 0)), "user", "U_X", "When the alert was raised")
        self.assertIn("No alert on account U_X by day 6 10:00", page.info[0].value)
        with mock.patch.object(sr, "missing_inputs", return_value=["entity_hours.parquet"]):
            page = self._start(self._open(at(6, 10, 0)), "user", "U_RT", "When the alert was raised")
        self.assertIn("its inputs are missing: entity_hours.parquet", page.info[0].value)


class V5SocPartsTests(unittest.TestCase):
    def test_blocked_logons_leave_the_events_in_order(self):
        d2 = 86400  # the invented run: U_SYN_01 reset and C_SYN_02 isolated from day 2 02:00
        evts = [(d2 + 100, "U_SYN_09", "C_SYN_02", "C_SYN_05", True, True),     # before: kept
                (d2 + 7300, "U_SYN_09", "C_SYN_02", "C_SYN_05", False, True),   # from the isolated host
                (d2 + 7400, "U_SYN_01", "C_SYN_08", "C_SYN_05", True, False),   # by the reset account
                (d2 + 7500, "U_SYN_09", "C_SYN_08", "C_SYN_05", True, False)]   # neither: kept
        self.assertEqual(sd.without_blocked(evts, soc.synthetic_run()), [evts[0], evts[3]])
        self.assertIs(sd.without_blocked(evts, None), evts)

    def test_red_team_targets_in_the_runs_world(self):
        d2 = 86400  # the invented run: C_SYN_02 isolated from day 2 02:00, so its later step never happens
        with duckdb.connect() as con:
            con.execute('CREATE TABLE redteam (time BIGINT, "user" VARCHAR, src_comp VARCHAR, dst_comp VARCHAR)')
            con.execute("INSERT INTO redteam VALUES (?, 'U_SYN_09', 'C_SYN_02', 'C_A'), (?, 'U_SYN_09', 'C_SYN_02', "
                        "'C_B')", [d2 + 100, d2 + 7300])
            steps, in_run = sd.red_team_steps(con), sd.red_team_steps(con, soc.synthetic_run())
        self.assertEqual(sd.red_team_targets(steps, "host", "C_SYN_02", 1, 2 * d2), ({"C_A", "C_B"},) * 2)
        self.assertEqual(sd.red_team_targets(in_run, "host", "C_SYN_02", 1, 2 * d2), ({"C_A"},) * 2)
        self.assertEqual(sd.red_team_targets(steps, "user", "U_SYN_09", d2 + 200, 2 * d2), ({"C_A", "C_B"}, {"C_B"}))
        self.assertEqual(sd.red_team_targets(steps, "host", "C_SYN_02", 1, d2 + 200), ({"C_A"},) * 2)  # at the clock

    def test_isolated_and_reset_columns_appear_with_the_soc_only(self):
        order = sd.check_order(toy_nodes(), LATER)
        table = check_table(order, "host", "S", 10 * 3600, isolated={"R": 2 * 86400})
        self.assertEqual(list(table.columns[:4]), ["#", "Group", "Host", "Isolated until"])
        self.assertEqual(table.set_index("Host").loc["R", "Isolated until"], "🔒 end of day 2")
        self.assertNotIn("Isolated until", check_table(order, "host", "S", 10 * 3600).columns)
        accounts = accounts_table(order, reset={"u3": 2 * 86400}).set_index("Account")
        self.assertEqual((accounts.columns[-1], accounts.loc["u3", "Reset until"]),
                         ("Reset until", "🔒 end of day 2"))

    def test_an_isolated_host_can_no_longer_spread(self):
        nodes = pd.DataFrame({"host": ["A", "B", "C"], "t_reached": [10 * H] * 3})
        # A is back when its window closes; B back before, so it can spread again then; C was not isolated
        isolated = {"A": 10 * H + sd.WINDOW, "B": 20 * H}
        self.assertEqual(list(sd.can_spread(nodes, 12 * H, isolated)), [False, True, True])
        self.assertEqual(list(sd.can_spread(nodes, 12 * H)), [True] * 3)
        order = sd.check_order(toy_nodes(), 12 * H, {"R": 12 * H + sd.WINDOW})
        self.assertEqual(list(order.loc[order["host"].isin(["R", "L01"]), "open"]), [False, True])

    def test_an_isolated_host_is_drawn_as_a_lock(self):
        order = sd.check_order(toy_nodes(), LATER)
        plain = build_figure(*layout(order, "S"), order, 1, LATER)
        cut = {"X": 2 * 86400, "R": 2 * 86400, "S": 2 * 86400, "L03": 2 * 86400}  # leaf, relay, start, a dot
        fig = build_figure(*layout(order, "S"), order, 1, LATER, isolated=cut)
        self.assertEqual(len(fig.data), len(plain.data) + 1)  # the locks; no frame, which would read as the host picked
        locked = next(t for t in fig.data if t.name == "locked")
        self.assertIs(fig.data[-1], locked)  # last, so nothing covers a lock
        at = {}  # where each host's mark is, and whether it shows
        for t in fig.data:
            if t.customdata is not None and t.mode in ("markers", "markers+text") and t.xaxis != "x2":
                for i, h in enumerate(t.customdata):
                    opacity = t.marker.opacity[i] if isinstance(t.marker.opacity, tuple) else t.marker.opacity
                    at[h] = (t.x[i], t.y[i], opacity)
        locks = {(x, y): size for x, y, size in zip(locked.x, locked.y, locked.textfont.size)}
        for h, size in (("X", LOCK_PX), ("R", LOCK_PX), ("S", ROOT_LOCK_PX), ("L03", DOT_LOCK_PX)):
            x, y, opacity = at[h]
            self.assertEqual((locks[(x, y)], opacity), (size, 0))  # the lock in place of the mark, hidden
        self.assertEqual(set(locked.text), {"🔒"})
        self.assertEqual(at["Y"][2], 1)
        names = next(t for t in fig.data if t.mode == "markers+text" and t.marker.opacity == 0)
        self.assertEqual(list(names.text), ["Y", "X", "R"])  # names stay as they are, centred where they were
        r = next(t for t in fig.data if t.customdata is not None and "R" in list(t.customdata)
                 and t.hovertext is not None)
        self.assertIn("Isolated by the SOC until end of day 2", r.hovertext[list(r.customdata).index("R")])
        self.assertTrue(any("🔒 isolated now" in a.text for a in fig.layout.annotations))
        self.assertFalse(any("isolated now" in a.text for a in plain.layout.annotations))

    def test_the_start_cut_off_on_the_strip(self):
        order = sd.check_order(toy_nodes(), LATER)
        cut = (20 * H, 20 * H + 86400)
        fig = build_figure(*layout(order, "S"), order, 1, LATER, cuts=(cut,))
        bars = [s for s in fig.layout.shapes if s.xref == "x2" and s.type == "line"]
        self.assertEqual([(s.x0, s.x1, s.y0, s.y1) for s in bars],
                         [(sd.to_day(cut[0]), sd.to_day(cut[1]), CUT_BAR_Y, CUT_BAR_Y)])  # as long as it held
        line = next(t for t in fig.data if t.name == "cut")  # where it began, across the strip, with when on hover
        heights = [y for y in line.y if y is not None]
        self.assertEqual((set(line.x), min(heights), max(heights)), ({sd.to_day(cut[0])}, 0, 18))  # 18 toy hosts
        self.assertEqual(line.hovertext[0], "S isolated day 1 20:00 to day 2 20:00")
        name = next(a for a in fig.layout.annotations if a.text == "S isolated")
        self.assertEqual(name.font.shadow, HALO)  # readable even where the count's line crosses it
        # begun before the tree's start: no line, the bar from the start; still held at Now: the bar ends there
        fig = build_figure(*layout(order, "S"), order, 30 * H, LATER, seed_type="user", cuts=((H, 2 * LATER),))
        bars = [s for s in fig.layout.shapes if s.xref == "x2" and s.type == "line"]
        self.assertEqual([(s.x0, s.x1) for s in bars], [(sd.to_day(30 * H), sd.to_day(LATER))])
        self.assertNotIn("cut", [t.name for t in fig.data])
        self.assertIn("S reset", [a.text for a in fig.layout.annotations])

    def test_the_cut_name_keeps_clear_of_the_count(self):
        name, now = "C17693 isolated", 100 * H  # the name covers about 22 h of this strip at its narrowest
        half_then_all = np.array([2 * H] * 10 + [20 * H] * 10)  # half the hosts early, the rest soon after the cut
        # the count reaches the top just right of the line: the name goes at the bottom, which it leaves free
        self.assertEqual(_cut_name_place(half_then_all, 15 * H, 1, now, name), ("right", True))
        # right of the line the count climbs through both: the left, flat and low, keeps the top free
        low_then_all = np.array([H] * 2 + [45 * H] * 18)
        self.assertEqual(_cut_name_place(low_then_all, 40 * H, 1, now, name), ("left", False))
        # in the right half the name goes left of the line, unless another cut-off's line is there
        self.assertEqual(_cut_name_place(half_then_all, 60 * H, 1, now, name), ("left", True))
        self.assertEqual(_cut_name_place(half_then_all, 60 * H, 1, now, name, [50 * H]), ("right", True))

    def test_the_soc_line_over_the_tree(self):
        run, d2 = soc.synthetic_run(), 86400  # U_SYN_01 reset and C_SYN_02 isolated from day 2 02:00

        def line(now, hosts=("C_SYN_02", "C_X"), accounts=("U_SYN_01",), start=1, without=1, of=run):
            return re.sub("<[^>]+>", "", _soc_status(of, now, set(hosts), set(accounts), start, without))

        self.assertEqual(line(d2 + H), "SOC (the automatic team): nothing cut off yet.")
        self.assertEqual(line(d2 + 2 * H + 1800, without=1200),
                         "SOC (the automatic team): isolated now 🔒 C_SYN_02 until day 3 02:00; reset now 🔒 U_SYN_01 "
                         "until day 2 03:00. Without the SOC's cut-offs, this tree would have reached 1,200 hosts by "
                         "now.")
        # the account back, then the host too: still named, without the lock
        self.assertEqual(line(d2 + 5 * H), "SOC (the automatic team): isolated now 🔒 C_SYN_02 until day 3 02:00; "
                                           "earlier, U_SYN_01 reset from day 2 02:00 to day 2 03:00. Without the "
                                           "SOC's cut-offs, this tree would have reached 1 host by now.")
        self.assertTrue(line(3 * d2).startswith(
            "SOC (the automatic team): nothing in this tree is cut off now; earlier, C_SYN_02 isolated from day 2 "
            "02:00 to day 3 02:00, U_SYN_01 reset from day 2 02:00 to day 2 03:00."))
        # cut-offs of hosts and accounts outside the tree, or lifted before it starts, are not its own
        self.assertIn("nothing in this tree has been cut off.", line(3 * d2, hosts=["C_X"], accounts=[]))
        self.assertIn("nothing in this tree has been cut off.", line(3 * d2, start=2 * d2 + 3 * H))
        self.assertTrue(line(3 * d2, without=None).endswith("day 2 03:00."))  # not in an evaluation: no count
        many = dataclasses.replace(run, actions=pd.DataFrame(
            [(f"A{i}", "A1", soc.ISOLATE_HOST, f"C{i}", d2, 3 * d2) for i in range(5)], columns=soc.COLUMNS["actions"]))
        self.assertIn("isolated now 🔒 C0 until end of day 3, 🔒 C1 until end of day 3, 🔒 C2 until end of day 3 and "
                      "2 more.", line(2 * d2, hosts=[f"C{i}" for i in range(5)], of=many))

    def test_the_lists_lock_what_is_cut_off_and_fit_it(self):
        order = sd.check_order(toy_nodes(), LATER)
        table = check_table(order, "host", "S", 10 * H, isolated={"R": 2 * 86400}).set_index("Host")
        self.assertEqual(list(table["Isolated until"]), ["", "🔒 end of day 2"] + [""] * 17)  # the start, then R
        # an account's tree: the hosts its logons came from, isolated now, are locked where they are named
        by_account = check_table(order, "user", "S", 10 * H, isolated={"R": 2 * 86400}).set_index("Host")
        self.assertEqual(by_account.loc[["X", "Y", "R"], "From host"].tolist(), ["🔒 R", "🔒 R", "S"])
        widths = _name_widths(check_table(order, "host", "S", 10 * H, isolated={}))
        # as wide as its name while empty, so a time to come is not cut; then as its longest time
        self.assertEqual(widths["Isolated until"]["width"], int(NAME_CHAR_PX * len("Isolated until")) + 24)
        self.assertEqual(_name_widths(table.reset_index())["Isolated until"]["width"],
                         int(NAME_CHAR_PX * len("🔒 end of day 2")) + 24)

if __name__ == "__main__":
    unittest.main()
