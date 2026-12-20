"""Exercise navigation and shared clock controls in the dashboard shell."""

import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from dashboard import soc_replay as sr
from dashboard import soc_state as soc

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")


class DashboardShellTests(unittest.TestCase):
    def test_navigation_and_clock_settings(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.sidebar.radio), 0)
        self.assertEqual(app.session_state["clock_value"], 0)

        app.selectbox(key="clock_day_0").set_value(2).run()
        app.number_input(key="clock_hour_0").set_value(6).run()
        self.assertEqual(app.session_state["clock_value"], 86400 + 6 * 3600)
        nav = app.get("segmented_control")[0]
        self.assertEqual(nav.key, "dashboard_view_current")
        self.assertEqual(nav.value, "Master")
        nav.set_value("V4").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["clock_value"], 86400 + 6 * 3600)
        app.button(key="clock_toggle").click().run()
        self.assertTrue(app.session_state["clock_playing"])
        self.assertEqual(app.session_state["clock_value"], 86400 + 7 * 3600)
        app.button(key="clock_toggle").click().run()
        self.assertFalse(app.session_state["clock_playing"])
        self.assertEqual(app.session_state["clock_value"], 86400 + 7 * 3600)

    def test_soc_mode_switch(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertEqual(app.radio(key="soc_mode_switch").value, soc.MANUAL)  # on duty by default
        app.radio(key="soc_mode_switch").set_value(soc.AUTO).run()
        self.assertEqual(app.session_state[sr.MODE_KEY], soc.AUTO)
        app.segmented_control(key="dashboard_view_current").set_value("V5").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.radio(key="soc_mode_switch").value, soc.AUTO)  # kept across views

    def test_presentation_switch_preserves_navigation(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertEqual(app.radio(key="dashboard_presentation").value, "Current")
        app.radio(key="dashboard_presentation").set_value("Previous GUI").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["dashboard_view"], "Master")
        self.assertEqual(app.radio(key="dashboard_view_previous").value, "Master")
        app.radio(key="dashboard_view_previous").set_value("V4").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("V4 · Entity profile" in item.value for item in app.subheader))
        app.radio(key="dashboard_presentation").set_value("Current").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["dashboard_view"], "V4")
        self.assertEqual(app.segmented_control(key="dashboard_view_current").value, "V4")


if __name__ == "__main__":
    unittest.main()
