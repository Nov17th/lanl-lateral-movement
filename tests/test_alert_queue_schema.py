"""Keep V3 usable with older TV4 hour exports without leaking day-level reasons."""

import unittest
from unittest.mock import patch

import pandas as pd

from dashboard.views import alert_queue


class AlertQueueSchemaTests(unittest.TestCase):
    def test_missing_hour_reason_does_not_use_day_peak_reason(self):
        days = pd.DataFrame({
            "user_id": ["U1", "U1"],
            "day": [1, 2],
            "score_full": [1.0, 2.0],
            "top_dst_comp": ["C1", "C2"],
            "reason_text": ["Day 1 peak", "Later day 2 peak"],
        })
        hours = pd.DataFrame({
            "user_id": ["U1"],
            "day": [2],
            "hour_of_day": [0],
            "score_full": [2.0],
            "n_new_user_dst": [1],
            "top_dst_comp": ["C2"],
        })
        alert_queue.queue.clear()
        with patch.object(alert_queue, "_read", side_effect=[days, hours]):
            result = alert_queue.queue("unused-tv4-schema-fixture", "user", "score_full", 1)
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["reason_text"], "Unavailable in this hourly export")


if __name__ == "__main__":
    unittest.main()
