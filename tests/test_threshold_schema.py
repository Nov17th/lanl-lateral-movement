"""V7 displays older Q6 exports without claiming statistics they lack."""

from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from dashboard.views import threshold_selection

APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


class ThresholdSchemaTests(unittest.TestCase):
    def test_old_export_renders_with_explicit_gaps(self):
        curves = pd.DataFrame({
            "run_tag": ["post_review", "post_review"],
            "method": ["full", "no_ntlm"],
            "target_budget": [20, 20],
            "threshold": [3.0, 2.0],
            "alerts_per_day_eval": [20.0, 20.0],
            "alerts_per_day_quiet": [2.0, 2.0],
            "recall_user_day": [0.3, 0.2],
            "recall_event": [0.4, 0.3],
            "median_latency_hours": [1.0, 2.0],
            "iqr_latency_hours": [0.5, 1.0],
        })
        with patch.object(threshold_selection, "_resolve_tv4_dir", return_value=Path("fixture")), \
             patch.object(threshold_selection, "load_eval_data", return_value=(curves, {})):
            app = AppTest.from_file(str(APP), default_timeout=15)
            app.session_state["dashboard_view"] = "V7"
            app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any("older schema" in item.value for item in app.warning))
        self.assertIn("X_d median 3.00", app.metric[0].delta)
        self.assertNotIn("range", app.metric[0].delta)
        self.assertEqual(app.metric[2].value, "60 min")


if __name__ == "__main__":
    unittest.main()
