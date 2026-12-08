"""Verify the proposed handoff context and synthetic fixture."""

import unittest

from dashboard.investigation import InvestigationContext, synthetic_alerts
from dashboard.profile_data import profile_events, synthetic_profile_events


class InvestigationTests(unittest.TestCase):
    def test_mock_alerts_resolve_to_anchor_day_events(self):
        for context in synthetic_alerts().values():
            day = (context.time_seconds - 1) // 86400 + 1
            events = profile_events(synthetic_profile_events(), context.entity_type, context.entity_id, day, day)
            self.assertIn(context.time_seconds, events.time_seconds.tolist())

    def test_invalid_contexts(self):
        for args in [("machine", "C", 1), ("user", "", 1), ("host", "C", 0), ("user", "U", True)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                InvestigationContext(*args)


if __name__ == "__main__":
    unittest.main()
