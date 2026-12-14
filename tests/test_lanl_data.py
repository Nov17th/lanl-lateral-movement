"""Exercise real-data adapters on small temporary Parquet partitions."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd
import duckdb

from dashboard.lanl_data import available_days, hourly_counts, profile


class LanlDataTests(unittest.TestCase):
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
            ], columns=["time", "src_user", "src_comp", "dst_comp", "auth_orient", "outcome", "day"])
            edge = pd.DataFrame([("U@D", "B", 1)], columns=["src_user", "dst_comp", "first_time"])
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
            self.assertEqual(rows.time_seconds.tolist(), [86401])
            self.assertFalse(rows.first_observed.iloc[0])


if __name__ == "__main__":
    unittest.main()
