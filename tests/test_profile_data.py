"""Verify profile ordering, first-observation history and filtering."""

import unittest

import pandas as pd

from dashboard.profile_data import profile_events, synthetic_profile_events


class ProfileTests(unittest.TestCase):
    def test_history_precedes_window_and_events_are_ordered(self):
        result = profile_events(synthetic_profile_events(), "user", "U_SYN_01", 3, 3)
        self.assertEqual(result["time_seconds"].tolist(), [172801])
        self.assertFalse(result.iloc[0]["first_observed"])
        all_events = profile_events(synthetic_profile_events(), "user", "U_SYN_01", 1, 3)
        self.assertEqual(all_events["time_seconds"].tolist(), [1, 7201, 86401, 172801])
        self.assertEqual(all_events["first_observed"].tolist(), [True, False, True, False])

    def test_host_incoming_and_outgoing_and_empty(self):
        events = synthetic_profile_events()
        host = profile_events(events, "host", "C_SYN_03", 1, 3)
        self.assertEqual(host["time_seconds"].tolist(), [86401, 90001, 172801])
        self.assertTrue(profile_events(events, "host", "unknown", 1, 3).empty)

    def test_tied_firsts_and_invalid_filter(self):
        events = pd.DataFrame([(1, "U", "A", "B"), (1, "U", "C", "B"), (2, "U", "A", "B")],
                              columns=["time_seconds", "user_id", "source_host", "dest_host"])
        self.assertEqual(profile_events(events, "user", "U", 1, 1)["first_observed"].tolist(), [True, True, False])
        with self.assertRaises(ValueError):
            profile_events(events, "other", "U", 1, 1)
        with self.assertRaises(ValueError):
            profile_events(events, "user", "U", 2, 1)


if __name__ == "__main__":
    unittest.main()
