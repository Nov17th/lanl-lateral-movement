"""The supervisor view must not leak future totals or invent coverage."""
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard.overview_data import completed_network, visible_alerts, completed_coverage, coverage_at


class SupervisorDataTests(unittest.TestCase):
    def test_hour_totals_reveal_at_end_and_respect_window(self):
        frame = pd.DataFrame({"hour_bin": [0, 1, 2], "auth_logons": [10, 20, 30]})
        self.assertTrue(completed_network(frame, 3599).empty)
        self.assertEqual(completed_network(frame, 3600).auth_logons.tolist(), [10])
        self.assertEqual(completed_network(frame, 7200, hours=1).auth_logons.tolist(), [20])

    def test_alert_window_excludes_future_and_old_boundary(self):
        frame = pd.DataFrame({"raised_at": [3600, 7200, 10800]})
        self.assertEqual(visible_alerts(frame, 7200, hours=1).raised_at.tolist(), [7200])

    def test_coverage_reveals_only_completed_days_and_keeps_unknown(self):
        frame = pd.DataFrame({"source": ["auth", "flows", "auth"], "day": [1, 1, 2],
                              "coverage": ["full", "sparse", "full"]})
        self.assertTrue(completed_coverage(frame, 86399).empty)
        known = completed_coverage(frame, 86400)
        self.assertEqual(known.day.tolist(), [1, 1])
        self.assertEqual(coverage_at(known, 1).to_dict(),
                         {"auth": "full", "flows": "sparse", "dns": "unknown", "proc": "unknown"})


class SupervisorNavigationTests(unittest.TestCase):
    def test_activity_normalization_and_profile_handoff(self):
        from contextlib import ExitStack
        from dashboard.views import activity_heatmap, entity_profile
        from dashboard.investigation import InvestigationContext
        path = str(Path(__file__).resolve().parents[1] / "dashboard/app.py")
        counts = pd.DataFrame({"entity": ["U_TEST", "U_TEST"], "hour": [0, 1], "login_count": [3, 1]})
        with ExitStack() as stack:
            for module in (activity_heatmap, entity_profile):
                stack.enter_context(patch.object(module, "available_days", return_value=[1]))
                stack.enter_context(patch.object(module, "entities", return_value=["U_TEST"]))
            stack.enter_context(patch.object(activity_heatmap, "hourly_counts", return_value=counts))
            profile = stack.enter_context(patch.object(entity_profile, "profile", return_value=(pd.DataFrame(), False)))
            app = AppTest.from_file(path, default_timeout=40)
            app.session_state["dashboard_view"] = "V2"
            app.session_state["clock_value"] = 7200
            app.session_state["investigation_context"] = InvestigationContext("host", "C_OLD", 1)
            app.run()
            app.multiselect(key="v2_entities_user").set_value(["U_TEST"]).run()
            app.toggle(key="v2_normalized").set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[1].value, "4")
            self.assertEqual(app.metric[2].value, "Unknown")  # day 1: no earlier day to compare with
            app.button(key="v2_open_profile").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["dashboard_view"], "V4")
            self.assertFalse(app.session_state["v4_use_ctx"])
            self.assertEqual(profile.call_args.args[1:3], ("user", "U_TEST"))
            self.assertEqual(app.session_state["clock_value"], 7200)

    def test_missing_inputs_and_workspace_drilldown_preserve_clock(self):
        path = str(Path(__file__).resolve().parents[1] / "dashboard/app.py")
        with patch("dashboard.views.master.data.read_table", return_value=(None, "Input unavailable")), \
             patch("dashboard.views.master._alerts", return_value=({"user": None, "host": None}, {})):
            app = AppTest.from_file(path, default_timeout=40).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["dashboard_view"], "Master")
            self.assertTrue(any("unavailable" in info.value for info in app.info))
            app.get_by_key("master_section").set_value("All workspaces").run()
            app.button(key="master_card_V8").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["dashboard_view"], "V8")
            self.assertEqual(app.session_state["clock_value"], 0)
            app.button(key="workspace_overview").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["dashboard_view"], "Master")


if __name__ == "__main__":
    unittest.main()
