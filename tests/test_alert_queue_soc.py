"""V3 with the SOC replay, on the invented world of test_soc_replay: the host tab lists what the SOC's host queue raises,
rows follow the session's budget schedule, each row shows what the SOC knows of it (warm-up on days 1-3), and a
decision may cut off a host the replay did not suggest. The view runs as the shell opens it (Streamlit's AppTest).
Run from the repo root: python -m unittest tests.test_alert_queue_soc"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard.views import alert_queue as v3
from tests.test_soc_replay import at
from tests.test_spread_graph_soc import _write

CHANGE = ((0, 1), (at(7, 0, 0), 2))  # budget 1, then 2 from day 7


def _v3_page():
    from dashboard.views import alert_queue
    alert_queue.render()


def _decide_page():
    """The decision panel on C_W1's host alert of day 4 (10:00), as V3 shows it once the row is picked."""
    import os
    from pathlib import Path
    import pandas as pd
    from dashboard.views import alert_queue
    sel = pd.Series({"day": 4, "hour_of_day": 10, "soc_hour": 10, "soc_status": "awaiting decision"})
    alert_queue._decision(Path(os.environ["LANL_OUT"]), sel, "host", "C_W1", 4 * 86400, "t")


class V3WithTheSocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.out = Path(cls._dir.name)
        _write(cls.out)
        # the columns of the real tables that the account tab shows and the replay does not read
        for name, extra in (("alerts_user_hour", {"top_dst_comp": "C_T1", "n_new_user_dst": 1, "reason_text": "r"}),
                            ("alerts_user_day", {"top_dst_comp": "C_T1"})):
            path = cls.out / "tv4" / f"{name}.parquet"
            pd.read_parquet(path).assign(**extra).to_parquet(path)
        cls.tv4 = str(cls.out / "tv4")
        cls.inputs = sr.load_inputs(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_OUT": str(self.out)}))

    def test_host_rows_are_the_soc_host_queue(self):
        for sched in (((0, 1),), CHANGE):
            q = v3.on_schedule(lambda b: v3.crossings(self.tv4, "score_full", b), sched)
            hosts = v3.by_source_host(q, "score_full")
            hosts = hosts[hosts["day"] >= sr.Policy().first_day]
            c = sr._candidates(self.inputs, sched, sr.Policy().first_day)
            c = c[c["kind"] == "host"].groupby(["entity", "day"])["hour"].min()
            self.assertEqual(sorted(zip(hosts["primary_src_comp"], hosts["day"], hosts["hour_of_day"])),
                             sorted((e, d, h) for (e, d), h in c.items()))

    def test_rows_follow_the_budget_they_were_raised_under(self):
        q = v3.on_schedule(lambda b: pd.DataFrame({"raised_at": [at(6, 11, 0), at(8, 11, 0)], "b": b}), CHANGE)
        self.assertEqual(sorted(zip(q["raised_at"], q["b"])), [(at(6, 11, 0), 1), (at(8, 11, 0), 2)])

    def test_soc_status_warm_up_and_not_raised(self):
        raised = pd.DataFrame({"kind": ["account"], "entity": ["U_BG1"], "day": [6], "hour": [12],
                               "status": [soc.OPEN]})
        q = pd.DataFrame({"user_id": ["U_BG1", "U_BG1", "U_BG2"], "day": [3, 6, 6], "hour_of_day": [10, 10, 10]})
        s = v3.with_soc_status(q, "account", "user_id", raised)
        self.assertEqual(list(s["soc_status"]), [v3.WARMUP, soc.OPEN, v3.NOT_RAISED])
        self.assertEqual(s.loc[1, "soc_hour"], 12)  # the hour the replay raised it, after a cut-off

    def test_typed_names_are_checked_against_the_logons_seen(self):
        self.assertEqual(v3.known_names([" c_rt", "C_NOPE"], ["C_RT", "C_W1"]), (["C_RT"], ["C_NOPE"]))
        self.assertEqual(v3.known_names(["C_ANY"], None), (["C_ANY"], []))

    def test_isolating_a_host_not_suggested_stops_the_attack(self):
        """C_RT is not in C_W1's alert hour, but the analyst knows it: isolated on day 4, RT1 on day 6 never happens."""
        state = {}
        sr.decide(state, at(4, 11, 0), {"kind": "host", "entity": "C_W1", "day": 4, "hour": 10}, soc.MALICIOUS,
                  [(soc.ISOLATE_HOST, "C_RT")])
        self.assertNotIn((soc.ISOLATE_HOST, "C_RT"),
                         sr.suggested_targets(self.out, {"kind": "host", "entity": "C_W1", "day": 4, "hour": 10}))
        run = sr.replay(self.inputs, ((0, 1),), decided=sr.decisions(state))
        a = run.alerts
        self.assertFalse(((a["entity"] == "U_RT") & (a["day"] == 6)).any())
        self.assertIn(at(6, 2, 100), set(run.eradicated["time"]))

    def _open(self, now):
        page = AppTest.from_function(_v3_page, default_timeout=30)
        page.session_state["clock_in_shell"] = True
        page.session_state["clock_value"] = now
        page.session_state[sr.MODE_KEY] = soc.MANUAL
        page.session_state["v3_days_back"] = 58
        return page.run()

    def test_view_shows_the_soc_status_and_the_budget_is_the_sessions(self):
        page = self._open(at(6, 12, 0))
        self.assertFalse(page.exception)
        table = page.dataframe[0].value
        self.assertEqual(list(table.columns[:2]), ["Status", "Actions"])  # first, so a decision shows unopened
        self.assertIn("Warm-up", set(table["Status"]))
        self.assertEqual(page.select_slider(key=v3.BUDGET_KEY).value, sr.budget_now({}, at(6, 12, 0)))
        page.select_slider(key=v3.BUDGET_KEY).set_value(50).run()
        self.assertEqual(page.session_state[sr.SCHEDULE_KEY][-1], (at(6, 12, 0), 50))
        decided = (at(6, 12, 0), "account", "U_BG1", 6, 10, soc.BENIGN, ())
        page.session_state[sr.DECISIONS_KEY] = (decided,)
        page.session_state["clock_value"] = at(5, 0, 0)  # the clock moved back: showing the view rewrites nothing
        page.run()
        self.assertFalse(page.exception)
        self.assertEqual(page.session_state[sr.DECISIONS_KEY], (decided,))
        self.assertEqual(page.select_slider(key=v3.BUDGET_KEY).value, sr.budget_now({}, 0))

    def test_decision_form_records_the_suggested_cut_offs(self):
        page = AppTest.from_function(_decide_page, default_timeout=30)
        page.run()
        self.assertFalse(page.exception)
        page.button[0].click().run()
        self.assertFalse(page.exception)
        (d,) = page.session_state[sr.DECISIONS_KEY]
        self.assertEqual(d[1:6], ("host", "C_W1", 4, 10, soc.MALICIOUS))


if __name__ == "__main__":
    unittest.main()
