"""The Overview tab, the views keeping their settings across tabs, and the hand-offs between views.
Run from the repo root: python -m unittest tests.test_overview_shell"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import soc_state as soc
from dashboard.views import alert_queue as v3
from dashboard.views import entity_profile as v4
from tests.test_spread_graph_soc import _write

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")
DAY = 86400


class OverviewShellTests(unittest.TestCase):
    def test_the_shift_opens_on_the_overview(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.segmented_control(key="dashboard_view").value, "Overview")

    def test_a_view_keeps_its_settings_while_another_is_shown(self):
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        _write(Path(out.name))  # the invented world of the SOC tests: tv4/ and the replay's inputs
        for name, extra in (("alerts_user_hour", {"top_dst_comp": "C_T1", "n_new_user_dst": 1, "reason_text": "r"}),
                            ("alerts_user_day", {"top_dst_comp": "C_T1"})):  # as test_alert_queue_soc
            path = Path(out.name) / "tv4" / f"{name}.parquet"
            pd.read_parquet(path).assign(**extra).to_parquet(path)
        self.enterContext(mock.patch.dict(os.environ, {"LANL_OUT": out.name}))
        app = AppTest.from_file(APP, default_timeout=30).run()
        app.session_state["clock_value"] = 4 * DAY
        app.segmented_control(key="dashboard_view").set_value("V3").run()
        app.text_input(key="v3_search").set_value("c148").run()
        app.slider(key="v3_days_back").set_value(3).run()
        app.segmented_control(key="dashboard_view").set_value("V7").run()
        app.segmented_control(key="dashboard_view").set_value("V3").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_input(key="v3_search").value, "c148")
        self.assertEqual(app.slider(key="v3_days_back").value, 3)

    def test_actions_read_as_isolate_then_reset(self):
        actions = pd.DataFrame({"alert_id": ["A1", "A1", "A1", "A2"],
                                "kind": [soc.RESET_ACCOUNT, soc.ISOLATE_HOST, soc.ISOLATE_HOST, soc.RESET_ACCOUNT],
                                "target": ["U1", "C2", "C1", "U9"]})
        self.assertEqual(v3.action_text(actions).to_dict(), {"A1": "isolate C1, C2; reset U1", "A2": "reset U9"})
        self.assertTrue(v3.action_text(None).empty)

    def test_a_decided_alert_is_greyed_and_a_waiting_one_stands_out(self):
        rows = pd.DataFrame({"Status": [v3.STATUS[s][0] for s in (soc.OPEN, soc.MALICIOUS, soc.BENIGN)],
                             "Alert": ["Host C1", "Host C2", "Host C3"]})
        waiting, malicious, benign = (v3.row_style(r) for _, r in rows.iterrows())
        self.assertIn("font-weight: 600", waiting[0])
        self.assertNotIn("background", waiting[0])  # coloured text is enough
        self.assertEqual(waiting[1], "")
        self.assertEqual(malicious, [v3.FADED] * 2)
        self.assertEqual(benign, malicious)  # a verdict is not a colour: both only ticked and greyed

    def test_the_network_line_is_ticked_by_whole_days(self):
        from dashboard.views.overview import _day_ticks
        vals, text = _day_ticks(3, 4)
        self.assertEqual(vals[0], 3)
        self.assertEqual(text, ["Day 3", "06:00", "12:00", "18:00", "Day 4", "06:00", "12:00", "18:00"])

    def test_v2_starts_on_the_day_the_first_account_left_the_host(self):
        self.assertEqual(v4.v2_start_day(pd.Series([2 * DAY + 55_349, 3 * DAY]), 4), 3)  # day 3 15:22
        self.assertEqual(v4.v2_start_day(pd.Series([100]), 4), 2)  # day 1: at least day 2, which has a history
        self.assertEqual(v4.v2_start_day(pd.Series([100]), 1), 1)


if __name__ == "__main__":
    unittest.main()
