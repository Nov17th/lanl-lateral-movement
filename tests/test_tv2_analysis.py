"""Boundary, missingness, causality and equal-workload tests for V1/V9."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from analysis.network_rhythm import add_band, acf_rows
from analysis.scaling_worker import compute
from analysis.tv2_common import result_hash
from dashboard.views.network_rhythm import completed_hours, history_status, above_reference, review_hours, timeline


class RhythmChecks(unittest.TestCase):
    def test_week_two_minimum_band_and_limited_history(self):
        frame = pd.DataFrame({"hour_bin": [0, 168, 336, 504], "hour": [0] * 4,
                              "value": [100., 120., 200., 1000.], "coverage": ["full"] * 4})
        result = add_band(frame, "value", "coverage")
        self.assertTrue(pd.isna(result.loc[0, "value_median"]))
        self.assertEqual(result.loc[1, "value_median"], 100.)
        self.assertEqual(result.loc[1, "value_lower"], 70.)
        self.assertEqual(result.loc[1, "value_upper"], 130.)
        self.assertEqual(result.loc[2, "value_median"], 110.)
        self.assertAlmostEqual(result.loc[2, "value_upper"], 110. + 3 * 1.4826 * 10)
        self.assertEqual(history_status(result, "value").tolist(),
                         ["No history", "Limited history", "Limited history", "Established history"])

    def test_thirty_percent_boundary_is_inclusive(self):
        frame = pd.DataFrame({"hour_bin": [0, 1, 168, 169], "hour": [0, 1, 0, 1],
                              "value": [100., 100., 130., 131.], "coverage": ["full"] * 4})
        result = add_band(frame, "value", "coverage")
        self.assertEqual(above_reference(result, "value").tolist(), [False, False, False, True])

    def test_selected_minimum_width_updates_band_and_review(self):
        frame = pd.DataFrame({"hour_bin": [0, 168, 336], "hour": [0] * 3,
                              "day": [1, 8, 15], "value": [100., 100., 125.],
                              "coverage": ["full"] * 3})
        for percent in (10, 20, 30):
            with self.subTest(percent=percent):
                result = add_band(frame, "value", "coverage", minimum_fraction=percent / 100)
                self.assertEqual(result.loc[2, "value_median"], 100.)
                self.assertAlmostEqual(result.loc[2, "value_lower"], 100. - percent)
                self.assertAlmostEqual(result.loc[2, "value_upper"], 100. + percent)
                self.assertEqual(review_hours(result, "value").hour_bin.tolist(),
                                 [336] if percent < 30 else [])
        frame["value"] = [80., 120., 125.]
        result = add_band(frame, "value", "coverage", minimum_fraction=0.10)
        self.assertAlmostEqual(result.loc[2, "value_upper"], 100. + 3 * 1.4826 * 20)

    def test_live_hours_appear_only_after_hour_end(self):
        frame = pd.DataFrame({"hour_bin": [0, 1, 23, 24, 1391]})
        for now, expected in [(0, []), (3599, []), (3600, [0]),
                              (7200, [0, 1]), (86400, [0, 1, 23]),
                              (90000, [0, 1, 23, 24]),
                              (58 * 86400, [0, 1, 23, 24, 1391])]:
            with self.subTest(now=now):
                self.assertEqual(completed_hours(frame, now).hour_bin.tolist(), expected)

    def test_live_reference_and_review_ignore_future_observations(self):
        frame = self.frame().rename(columns={"value": "auth_logons"})
        frame["day"] = frame.hour_bin // 24 + 1
        before = completed_hours(add_band(frame, "auth_logons", "coverage"), 8 * 86400)
        frame.loc[frame.hour_bin >= 8 * 24, "auth_logons"] = 999999
        after = completed_hours(add_band(frame, "auth_logons", "coverage"), 8 * 86400)
        pd.testing.assert_frame_equal(before, after)
        pd.testing.assert_frame_equal(review_hours(before, "auth_logons"),
                                      review_hours(after, "auth_logons"))

    def frame(self):
        hours = np.arange(42 * 24)
        return pd.DataFrame({"hour_bin": hours, "hour": hours % 24,
                             "value": np.repeat([100.] * 14 + [5.] * 28, 24),
                             "coverage": np.repeat(["full"] * 14 + ["partial"] * 28, 24)})

    def test_weekly_reference_limits_lookback_and_excludes_other_cycle_positions(self):
        frame = pd.DataFrame({"hour_bin": [0, 24, 168, 336, 504, 672, 840],
                              "hour": [0] * 7, "coverage": ["full"] * 7,
                              "value": [9999., 100000., 10., 20., 30., 40., 50.]})
        result = add_band(frame, "value", "coverage")
        self.assertTrue(result.loc[result.hour_bin < 168, "value_median"].isna().all())
        self.assertEqual(result.loc[6, "value_median"], 25.)
        self.assertEqual(result.loc[6, "value_history"], 4)

    def test_band_does_not_use_future(self):
        data = self.frame()
        before = add_band(data, "value", "coverage")
        data.loc[data.hour_bin >= 8 * 24, "value"] = 999999
        after = add_band(data, "value", "coverage")
        pd.testing.assert_frame_equal(before.loc[before.hour_bin < 8 * 24], after.loc[after.hour_bin < 8 * 24])

    def test_band_never_mixes_collection_regimes(self):
        result = add_band(self.frame(), "value", "coverage")
        self.assertTrue(result.loc[result.hour_bin == 14 * 24, "value_median"].isna().all())
        self.assertEqual(result.loc[result.hour_bin == 21 * 24, "value_median"].iloc[0], 5)

    def test_missing_observation_has_no_band(self):
        data = self.frame();data.loc[9 * 24, "value"] = np.nan
        result = add_band(data, "value", "coverage")
        self.assertTrue(pd.isna(result.loc[9 * 24, "value_lower"]))

    def test_acf_detects_daily_cycle_and_handles_constant_data(self):
        result = acf_rows(np.sin(np.arange(24 * 20) * 2 * np.pi / 24), "test", "full")
        self.assertGreater(next(r["acf"] for r in result if r["lag_hours"] == 24), .9)
        self.assertEqual(acf_rows(np.zeros(100), "test", "full"), [])

    def test_reference_fill_does_not_bridge_missing_history(self):
        frame = self.frame().rename(columns={"value": "auth_logons"})
        frame["day"] = frame.hour_bin // 24 + 1
        frame = add_band(frame, "auth_logons", "coverage")
        figure = timeline(frame, "auth_logons", "LogOn")
        fills = [trace for trace in figure.data if trace.fill == "tonexty"]
        self.assertEqual(len(fills), 2)
        self.assertLess(max(fills[0].x), 15)
        self.assertGreaterEqual(min(fills[1].x), 22)

    def test_review_hours_excludes_missing_ranges_and_shows_distinct_days(self):
        data = pd.DataFrame({
            "hour_bin": [336, 337, 360, 384, 408], "day": [15, 15, 16, 17, 18], "hour": [0, 1, 0, 0, 0],
            "auth_logons": [15., 20., 2., 100., 18.],
            "auth_logons_lower": [5., 5., 5., np.nan, 5.],
            "auth_logons_upper": [10., 10., 10., np.nan, 10.],
            "auth_logons_median": [7.] * 5,
        })
        result = review_hours(data, "auth_logons")
        self.assertEqual(result.hour_bin.tolist(), [337, 408])
        self.assertEqual(result.direction.tolist(), ["Above", "Above"])
        self.assertEqual(result.gap.tolist(), [10., 8.])
        traces = {trace.name: trace for trace in timeline(data, "auth_logons", "Logons").data}
        self.assertEqual(list(traces["Above upper bound"].y), [15., 20., 18.])
        self.assertEqual(list(traces["Top hours for review"].y), [20., 18.])

    def test_review_waits_until_week_three_while_week_two_band_stays_visible(self):
        data = pd.DataFrame({
            "hour_bin": [168, 335, 336], "day": [8, 14, 15], "hour": [0, 23, 0],
            "auth_logons": [1000., 900., 20.],
            "auth_logons_median": [7.] * 3,
            "auth_logons_lower": [5.] * 3, "auth_logons_upper": [10.] * 3,
        })
        self.assertTrue(above_reference(data, "auth_logons").all())
        review = review_hours(data, "auth_logons")
        self.assertEqual(review.hour_bin.tolist(), [336])
        traces = {trace.name: trace for trace in timeline(data, "auth_logons", "Logons").data}
        self.assertEqual(list(traces["Observed"].y), [1000., 900., 20.])
        self.assertEqual(list(traces["Past median"].y), [7., 7., 7.])
        self.assertEqual(list(traces["Above upper bound"].y), [20.])
        self.assertEqual(list(traces["Top hours for review"].y), [20.])
        self.assertTrue(review_hours(data[data.day <= 14], "auth_logons").empty)


class WorkloadChecks(unittest.TestCase):
    def test_hour_boundaries_logon_filter_and_flow_only_hour(self):
        expected = [[0, 2, 1, 10], [1, 0, 1, 20], [23, 1, 0, 0], [24, 1, 1, 30]]
        with tempfile.TemporaryDirectory() as folder:
            auth = Path(folder) / "auth.parquet"
            flows = Path(folder) / "flows.parquet"
            pd.DataFrame({"time": [1, 3600, 3601, 86400, 86401],
                          "auth_orient": ["LogOn", "LogOn", "LogOff", "LogOn", "LogOn"]}).to_parquet(auth)
            pd.DataFrame({"time": [1, 3601, 86401], "bytes": [10, 20, 30]}).to_parquet(flows)
            for engine in ("pandas", "duckdb"):
                with self.subTest(engine=engine):
                    result = compute(engine, [str(auth)], [str(flows)])
                    self.assertEqual(result["result_hash"], result_hash(expected))
                    self.assertEqual(result["auth_logons"], 4)
                    self.assertEqual(result["flow_rows"], 3)
                    self.assertEqual(result["flow_bytes"], 60)


if __name__ == "__main__":
    unittest.main()
