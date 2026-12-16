"""Check that the alert threshold uses only past days and the alert fires at the first crossing hour."""

import unittest

import numpy as np
import pandas as pd

from analysis.alerting import causal_thresholds, first_alert_hour, hour_end_second, hour_first_second, reference_days


class AlertingTests(unittest.TestCase):
    def test_reference_days_skip_warmup_and_future(self):
        self.assertEqual(reference_days(1), [])
        self.assertEqual(reference_days(4), [3])
        self.assertEqual(reference_days(6), [4, 5])
        self.assertEqual(reference_days(20), list(range(13, 20)))

    def test_threshold_ignores_same_day_scores(self):
        days = pd.DataFrame({"day": [4, 4, 4, 5, 5, 5], "s": [9.0, 5.0, 2.0, 100.0, 50.0, 40.0]})
        x = causal_thresholds(days, "s", [1, 2])
        self.assertEqual(x.loc[5, 1], 9.0)   # 1st highest of day 4, day 5's own 100 not used
        self.assertEqual(x.loc[5, 2], 5.0)
        self.assertTrue(np.isinf(x.loc[4, 1]))  # day 4's only reference day (3) is absent here
        floor = causal_thresholds(pd.DataFrame({"day": [4, 5], "s": [0.2, 0.1]}), "s", [1])
        self.assertEqual(floor.loc[5, 1], 1.0)  # never under MIN_SCORE

    def test_first_crossing_hour_not_peak(self):
        hours = pd.DataFrame({"u": ["A"] * 3, "day": [5] * 3, "hour_of_day": [2, 7, 9], "s": [3.0, 8.0, 4.0]})
        out = first_alert_hour(hours, "u", "s", pd.Series({5: 3.5}))
        self.assertEqual(int(out.loc[0, "alert_hour"]), 7)
        self.assertEqual(hour_first_second(5, 7), 4 * 86400 + 7 * 3600 + 1)
        self.assertEqual(hour_end_second(5, 7), 4 * 86400 + 8 * 3600)


if __name__ == "__main__":
    unittest.main()
