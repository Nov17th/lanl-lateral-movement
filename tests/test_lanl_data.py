"""Exercise real-data adapters on small temporary Parquet partitions."""

import tempfile
import unittest
from unittest import mock
from pathlib import Path

import pandas as pd
import duckdb

from dashboard.lanl_data import available_days, data_root, entities, hourly_counts, profile
from dashboard.spread_data import data_root as spread_data_root


class LanlDataTests(unittest.TestCase):
    def test_dashboard_views_share_local_default_and_environment_override(self):
        local = Path(__file__).resolve().parents[1] / "data"
        with mock.patch.dict("os.environ", {"LANL_OUT": ""}):
            self.assertEqual(data_root(), local)
            self.assertEqual(spread_data_root(), local)
        with mock.patch.dict("os.environ", {"LANL_OUT": str(local / "elsewhere")}):
            self.assertEqual(data_root(), local / "elsewhere")
            self.assertEqual(spread_data_root(), local / "elsewhere")

    def test_filters_first_seen_missing_days_and_limit(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            root = Path(tmp)
            auth = root / "clean" / "auth" / "day=2"
            auth.mkdir(parents=True)
            curated = root / "curated"
            curated.mkdir()
            events = pd.DataFrame([
                (86401, "U@D", "A", "B", "LogOn", "Success", 2),
                (86402, "U@D", "A", "B", "LogOn", "Success", 2),
                (86403, "U@D", "A", "B", "LogOn", "Fail", 2),
                (86404, "C$@D", "A", "B", "LogOn", "Success", 2),
                (86405, "U@D", "A", "B", "LogOff", "Success", 2),
            ], columns=["time", "src_user", "src_comp", "dst_comp", "auth_orient", "outcome", "day"]).assign(auth_type="NTLM")
            edge = pd.DataFrame([("U@D", "A", "B", False, 1), ("FUTURE@D", "X", "Y", False, 90000)], columns=["src_user", "src_comp", "dst_comp", "is_local", "first_time"])
            con = duckdb.connect()
            con.register("events", events)
            con.register("edge", edge)
            con.execute("COPY events TO ? (FORMAT PARQUET)", [str(auth / "part.parquet")])
            con.execute("COPY edge TO ? (FORMAT PARQUET)", [str(curated / "edge.parquet")])
            con.close()
            self.assertEqual(available_days(root), [2])
            counts = hourly_counts(root, "host", ["B"], 2, 2).set_index("hour")
            self.assertEqual(counts.loc[0, "login_count"], 2)
            self.assertEqual(counts.loc[1, "login_count"], 0)
            self.assertTrue(hourly_counts(root, "user", ["U@D"], 1, 2).login_count.isna().all())
            rows, truncated = profile(root, "user", "U@D", 2, 2, 1)
            self.assertTrue(truncated)
            self.assertEqual(rows.time_seconds.tolist(), [86402])
            self.assertFalse(rows.first_observed.iloc[0])
            self.assertNotIn("FUTURE@D", entities(root, "user", 86401))
            self.assertIn("FUTURE@D", entities(root, "user", 90000))
            self.assertNotIn("Y", entities(root, "host", 86401))
            self.assertEqual(entities(root, "user", 0), [])
            at_first = hourly_counts(root, "user", ["U@D"], 2, 2, now=86401).set_index("hour")
            self.assertEqual(at_first.loc[0, "login_count"], 1)
            self.assertTrue(pd.isna(at_first.loc[1, "login_count"]))
            at_second, _ = profile(root, "user", "U@D", 2, 2, now=86402)
            self.assertEqual(at_second.time_seconds.tolist(), [86401, 86402])
            at_first, _ = profile(root, "user", "U@D", 2, 2, now=86401)
            self.assertEqual(at_first.time_seconds.tolist(), [86401])
            before, _ = profile(root, "user", "U@D", 2, 2, now=86400)
            self.assertTrue(before.empty)

    def test_local_login_does_not_hide_first_remote_and_ties(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            root = Path(tmp)
            auth = root / "clean" / "auth" / "day=1"
            auth.mkdir(parents=True)
            curated = root / "curated"
            curated.mkdir()
            events = pd.DataFrame([
                (1, "U@D", "B", "B", "LogOn", "Success", 1),
                (10, "U@D", "A", "B", "LogOn", "Success", 1),
                (10, "U@D", "C", "B", "LogOn", "Success", 1),
                (11, "U@D", "A", "B", "LogOn", "Success", 1),
                (12, "U@D", "A", "D", "LogOn", "Success", 1),
            ], columns=["time", "src_user", "src_comp", "dst_comp", "auth_orient", "outcome", "day"]).assign(auth_type="NTLM")
            edge = pd.DataFrame([
                ("U@D", "B", "B", True, 1), ("U@D", "A", "B", False, 10),
                ("U@D", "C", "B", False, 10),
            ], columns=["src_user", "src_comp", "dst_comp", "is_local", "first_time"])
            con = duckdb.connect()
            con.register("events", events)
            con.register("edge", edge)
            con.execute("COPY events TO ? (FORMAT PARQUET)", [str(auth / "part.parquet")])
            con.execute("COPY edge TO ? (FORMAT PARQUET)", [str(curated / "edge.parquet")])
            con.close()
            rows, _ = profile(root, "user", "U@D", 1, 1, now=12)
            self.assertTrue(rows.iloc[0].is_local)
            self.assertTrue(pd.isna(rows.iloc[0].first_observed))
            self.assertEqual(rows.iloc[1:4].first_observed.tolist(), [True, True, False])
            self.assertTrue(pd.isna(rows.iloc[4].first_observed))
            before, _ = profile(root, "user", "U@D", 1, 1, now=9)
            self.assertEqual(before.time_seconds.tolist(), [1])


if __name__ == "__main__":
    unittest.main()
