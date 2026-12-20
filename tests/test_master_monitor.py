"""The global monitor must remain causal and avoid notification storms."""
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard import monitor_data as monitor
from dashboard import overview_data
from dashboard.views import master_monitor


def alerts(kind="user"):
    identity, score = ("user_id", "score_full") if kind == "user" else ("dst_comp", "score_host_q3")
    return pd.DataFrame({identity: ["A", "B", "C"], score: [3., 12., 30.],
        "threshold": [2., 5., 5.], "raised_at": [3600, 7200, 10800],
        "time_seconds": [1, 3601, 7201], "reason_text": ["Hourly evidence"] * 3})


class MonitorDataTests(unittest.TestCase):
    def test_target_host_queue_uses_first_crossing_hour(self):
        days = pd.DataFrame({"dst_comp": ["C1", "C1", "C1"], "day": [1, 2, 3],
                             "score_host_q3": [1., 2., 3.]})
        hours = pd.DataFrame({"dst_comp": ["C1", "C1", "C1"], "day": [3, 3, 3],
                              "hour_of_day": [8, 9, 10], "score_host_q3": [1., 4., 5.]})
        queue = monitor.host_queue(days, hours, 20)
        self.assertEqual(queue["hour_of_day"].tolist(), [9])
        self.assertEqual(queue["raised_at"].tolist(), [2 * 86400 + 10 * 3600])
        self.assertEqual(queue["time_seconds"].tolist(), [2 * 86400 + 9 * 3600 + 1])

    def test_priority_ranking_uses_each_queues_threshold(self):
        for kind in ("user", "host"):
            q = monitor.ranked_alerts(alerts(kind), kind)
            self.assertEqual(q.entity.tolist(), ["C", "B", "A"])
            self.assertEqual(q.priority.tolist(), [True, True, False])
            self.assertEqual(q.threshold_multiple.tolist(), [6., 2.4, 1.5])

    def test_invalid_thresholds_are_unknown_not_critical(self):
        frame = alerts().assign(threshold=[0, -1, np.nan])
        q = monitor.ranked_alerts(frame, "user")
        self.assertTrue(q.threshold_multiple.isna().all())
        self.assertFalse(q.priority.any())

    def test_initial_load_repeat_rewind_and_settings_are_silent(self):
        queues = {"user": monitor.ranked_alerts(alerts(), "user"), "host": None}
        signature = (24, 20, 2.)
        cursor, new = monitor.notification_batch(queues, 3600, signature, None)
        self.assertEqual(new, [])
        cursor, new = monitor.notification_batch(queues, 7200, signature, cursor)
        self.assertEqual([r["entity"] for r in new], ["B"])
        cursor, new = monitor.notification_batch(queues, 7200, signature, cursor)
        self.assertEqual(new, [])
        cursor, new = monitor.notification_batch(queues, 3600, signature, cursor)
        self.assertEqual(new, [])
        cursor, new = monitor.notification_batch(queues, 10800, (72, 20, 2.), cursor)
        self.assertEqual(new, [])

    def test_disabled_notifications_do_not_replay_a_backlog(self):
        queues = {"host": monitor.ranked_alerts(alerts("host"), "host")}
        cursor, _ = monitor.notification_batch(queues, 3600, (), None)
        cursor, new = monitor.notification_batch(queues, 7200, (), cursor, enabled=False)
        self.assertEqual(new, [])
        cursor, new = monitor.notification_batch(queues, 10800, (), cursor, enabled=True)
        self.assertEqual(new, [])

    def test_window_preserves_missing_latest_hour_and_previous_week_reference(self):
        from dashboard.views.network_rhythm import weekly_reference_data
        frame = pd.DataFrame({"hour_bin": [0, 168, 170], "day": [1, 8, 8], "hour": [0, 0, 2],
            "auth_logons": [100., 300., 99999.], "auth_coverage": ["observed"] * 3})
        full = weekly_reference_data(frame, "auth_logons")
        window = master_monitor.network_window(full, 170 * 3600, 24)
        self.assertEqual(window.loc[window.hour_bin == 168, "auth_logons_median"].iloc[0], 100.)
        self.assertTrue(pd.isna(window.iloc[-1].auth_logons))
        self.assertNotIn(99999., window.auth_logons.tolist())


class MonitorUITests(unittest.TestCase):
    def test_both_queues_notifications_and_controls_share_clock(self):
        def loader(now, hours, budget):
            return ({kind: overview_data.visible_alerts(alerts(kind), now, hours)
                     for kind in ("user", "host")}, {"user": "Loaded", "host": "Loaded"})

        with patch("dashboard.views.master._alerts", side_effect=loader), \
             patch.object(master_monitor, "_network", return_value=(None, "Input unavailable")):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard/app.py"), default_timeout=40)
            app.session_state["clock_value"] = 3600
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe), 2)
            self.assertEqual(len(app.toast), 0)
            app.session_state["clock_value"] = 7200
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.toast), 1)
            self.assertIn("2 new high-priority", app.toast[0].value)
            for table in app.dataframe:
                self.assertEqual(table.value.Entity.tolist(), ["B", "A"])
            app.run()
            self.assertEqual(len(app.toast), 0)
            app.segmented_control(key="master_window").set_value(72).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["clock_value"], 7200)
            self.assertEqual(len(app.toast), 0)


if __name__ == "__main__":
    unittest.main()
