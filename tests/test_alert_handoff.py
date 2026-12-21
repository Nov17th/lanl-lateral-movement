"""Exercise real shell navigation with a synthetic selected alert and mocked data readers."""

from contextlib import ExitStack
from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import clock
from dashboard.views import activity_heatmap, alert_queue, entity_profile, host_groups, spread_graph


APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")


class AlertHandoffTests(unittest.TestCase):
    def setUp(self):
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.selection = ["user", "U_TEST", 86401]

        def selected_alert():
            kind, entity, seconds = self.selection
            alert_queue._handoff(kind, entity, pd.Series({
                "time_seconds": seconds, "day": (seconds - 1) // clock.DAY + 1,
                "hour_of_day": ((seconds - 1) % clock.DAY) // clock.HOUR,
            }), "fixture")

        self.patches.enter_context(patch.object(alert_queue, "render", selected_alert))
        self.patches.enter_context(patch.object(entity_profile, "available_days", return_value=[1, 2, 3]))
        self.patches.enter_context(patch.object(entity_profile, "entities", return_value=["U_TEST", "C_TEST"]))
        self.profile = self.patches.enter_context(patch.object(
            entity_profile, "profile", return_value=(pd.DataFrame(), False)))
        # V2 on stand-in data: with LANL_OUT set, the real entity list would not hold the test's names
        self.patches.enter_context(patch.object(activity_heatmap, "data_root", return_value=Path("fixture")))
        self.patches.enter_context(patch.object(activity_heatmap, "available_days", return_value=[1, 2, 3, 4]))
        self.patches.enter_context(patch.object(activity_heatmap, "entities", return_value=["U_TEST", "C_TEST"]))
        self.patches.enter_context(patch.object(
            activity_heatmap, "hourly_counts",
            side_effect=lambda root, kind, ids, *days, now=None: pd.DataFrame(
                [(e, h, 0) for e in ids for h in range(24)], columns=["entity", "hour", "login_count"])))
        self.patches.enter_context(patch.object(spread_graph, "_root_or_stop", return_value="fixture"))
        self.spread = self.patches.enter_context(patch.object(spread_graph, "render_spread"))
        self.patches.enter_context(patch.object(host_groups, "_roots_or_stop", return_value=("fixture", "fixture")))
        self.groups = self.patches.enter_context(patch.object(host_groups, "render_spread"))

    def app(self):
        app = AppTest.from_file(APP, default_timeout=30)
        app.session_state["dashboard_view"] = "V3"
        app.session_state[clock.VALUE_KEY] = 90000
        return app.run()

    def test_buttons_route_to_real_views_with_same_entity_and_time(self):
        for target in ("V4", "V5", "V6"):
            with self.subTest(target=target):
                app = self.app()
                app.session_state[f"{target.lower()}_use_ctx"] = False
                app.button(key=f"fixture_{target.lower()}").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state["dashboard_view"], target)
                self.assertEqual(app.session_state[clock.VALUE_KEY], 90000)
                ctx = app.session_state["investigation_context"]
                self.assertEqual((ctx.entity_type, ctx.entity_id, ctx.time_seconds), ("user", "U_TEST", 86401))
                self.assertTrue(app.session_state[f"{target.lower()}_use_ctx"])
                if target == "V4":
                    self.assertEqual(self.profile.call_args.args[1:3], ("user", "U_TEST"))
                    self.assertEqual(self.profile.call_args.kwargs["now"], 90000)
                elif target == "V5":
                    self.assertEqual(self.spread.call_args.args[1:4], ("user", "U_TEST", 86401))
                else:
                    self.assertEqual(self.groups.call_args.args[2:5], ("user", "U_TEST", 86401))

    def test_check_activity_opens_v2_on_the_alerted_entity_from_the_day_before(self):
        for kind, entity, v2_kind in (("user", "U_TEST", "User"), ("host", "C_TEST", "Destination host")):
            with self.subTest(kind=kind):
                self.selection[:] = [kind, entity, 3 * clock.DAY + 8 * clock.HOUR + 1]  # day 4 08:00
                app = self.app()
                app.session_state[clock.VALUE_KEY] = 3 * clock.DAY + 9 * clock.HOUR
                app.run()
                app.button(key="fixture_v2").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state["dashboard_view"], "V2")
                self.assertEqual(app.session_state["v2_kind"], v2_kind)
                self.assertEqual(app.session_state[f"v2_entities_{kind}"], [entity])
                self.assertEqual(app.multiselect(key=f"v2_entities_{kind}").value, [entity])  # shown on screen
                self.assertEqual(app.session_state["v2_start_day"], 3)  # 24 h before the alert hour

    def test_profile_changes_alert_and_hides_it_after_backward_clock_move(self):
        app = self.app()
        app.button(key="fixture_v4").click().run()
        app.get("segmented_control")[0].set_value("V3").run()
        self.selection[:] = ["host", "C_TEST", 90001]
        app.session_state[clock.VALUE_KEY] = 93600
        app.run()
        app.button(key="fixture_v4").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.profile.call_args.args[1:3], ("host", "C_TEST"))
        self.profile.reset_mock()
        app.session_state[clock.VALUE_KEY] = 90000
        app.run()
        self.profile.assert_not_called()
        self.assertTrue(any("not available" in message.value for message in app.info))
        app.button(key="v4_goto_alert").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state[clock.VALUE_KEY], 93600)
        self.assertEqual(self.profile.call_args.args[1:3], ("host", "C_TEST"))


if __name__ == "__main__":
    unittest.main()
