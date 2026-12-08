"""Check V2 time boundaries, aggregation and coverage semantics."""

import unittest

import pandas as pd

from dashboard.activity_data import aggregate_activity, synthetic_inputs


class ActivityAggregationTests(unittest.TestCase):
    def test_counts_and_incomplete_coverage(self):
        events, coverage = synthetic_inputs()
        result = aggregate_activity(events, coverage, "user_id", ["U_SYN_01"], 1, 2).set_index("hour")
        self.assertEqual(result.loc[1, "login_count"], 2)
        self.assertEqual(result.loc[8, "login_count"], 1)
        self.assertEqual(result.loc[3, "login_count"], 0)
        self.assertTrue(pd.isna(result.loc[5, "login_count"]))
        day_one = aggregate_activity(events, coverage, "user_id", ["U_SYN_01"], 1, 1).set_index("hour")
        self.assertEqual(day_one.loc[5, "login_count"], 0)

    def test_boundary_and_missing_coverage_record(self):
        events = pd.DataFrame([(86400, "U", "C"), (86401, "U", "C")], columns=["time_seconds", "user_id", "dest_host"])
        coverage = pd.DataFrame([(1, 23, True), (2, 0, True)], columns=["day", "hour", "covered"])
        first = aggregate_activity(events, coverage, "dest_host", ["C"], 1, 1).set_index("hour")
        second = aggregate_activity(events, coverage, "dest_host", ["C"], 2, 2).set_index("hour")
        self.assertEqual(first.loc[23, "login_count"], 1)
        self.assertEqual(second.loc[0, "login_count"], 1)
        self.assertTrue(pd.isna(first.loc[0, "login_count"]))
        self.assertTrue(pd.isna(aggregate_activity(events, coverage, "dest_host", ["C"], 1, 2).set_index("hour").loc[0, "login_count"]))

    def test_invalid_column_and_empty_selection(self):
        events, coverage = synthetic_inputs()
        with self.assertRaises(ValueError):
            aggregate_activity(events, coverage, "user_id; DROP TABLE events", ["U"], 1, 2)
        self.assertTrue(aggregate_activity(events, coverage, "user_id", [], 1, 2).empty)


if __name__ == "__main__":
    unittest.main()
