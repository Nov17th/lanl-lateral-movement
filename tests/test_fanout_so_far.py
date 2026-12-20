"""SMB/RPC fan-out up to the alert hour: no later flow, the hour's own source host, TV3's whole-day value at hour 23."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis.score_anomalies import fanout_so_far

DAY = 86400


def at(day, hour, minute=0):
    return (day - 1) * DAY + hour * 3600 + minute * 60 + 1


class FanoutSoFarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        flows = [  # (time, src, dst, dst_port)
            (at(2, 2), "A", "d1", "445"),
            (at(2, 3), "A", "d1", "445"),      # same destination again
            (at(2, 9, 59), "A", "d2", "139"),  # last second of hour 9
            (at(2, 10), "A", "d3", "135"),     # hour 10: not yet at the end of hour 9
            (at(2, 4), "A", "w", "80"),        # not SMB/RPC
            (at(2, 1), "B", "d1", "445"),
            (at(2, 1), "B", "d2", "445"),
            (at(2, 1), "B", "d3", "445"),
            (at(2, 23, 59), "B", "d4", "445"),
        ]
        f = pd.DataFrame(flows, columns=["time", "src_comp", "dst_comp", "dst_port"])
        (root / "flows" / "day=2").mkdir(parents=True)
        f.to_parquet(root / "flows" / "day=2" / "data_0.parquet")
        hd = pd.DataFrame({"host": ["A", "B", "C"], "flow_coverage": "full",
                           "fanout_smb_rpc": [3, 4, 0]})
        for day, cov in ((2, "full"), (30, "none")):
            (root / "curated" / "host_day" / f"day={day}").mkdir(parents=True)
            hd.assign(flow_coverage=cov).to_parquet(root / "curated" / "host_day" / f"day={day}" / "data_0.parquet")
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def run_hours(self, rows):
        uh = pd.DataFrame(rows, columns=["user_id", "day", "hour_of_day", "primary_src_comp"])
        out = fanout_so_far(self.root / "flows", self.root / "curated", uh)
        return out.set_index(["user_id", "day", "hour_of_day"])

    def test_counts_only_up_to_the_end_of_the_hour(self):
        out = self.run_hours([("u", 2, 1, "A"), ("u", 2, 5, "A"), ("u", 2, 9, "A"), ("u", 2, 10, "A")])
        self.assertEqual(out["src_fanout_smb_rpc"].tolist(), [0, 1, 2, 3])

    def test_rank_is_cut_at_the_same_hour_for_every_host(self):
        out = self.run_hours([("u", 2, 9, "A"), ("v", 2, 9, "B"), ("w", 2, 9, "C")])
        # hour 9: A=2, B=3, C=0 -> ranks 0.5, 1.0, 0.0 (B's hour-23 destination is not counted yet)
        self.assertEqual(out["src_fanout_smb_rpc"].tolist(), [2, 3, 0])
        self.assertEqual(out["src_fanout_rank_pct"].tolist(), [0.5, 1.0, 0.0])

    def test_hour_23_equals_the_whole_day_value(self):
        out = self.run_hours([("u", 2, 23, "A"), ("v", 2, 23, "B"), ("w", 2, 23, "C")])
        self.assertEqual(out["src_fanout_smb_rpc"].tolist(), [3, 4, 0])

    def test_days_without_flows_and_unknown_hosts_get_no_number(self):
        out = self.run_hours([("u", 30, 5, "A"), ("v", 2, 5, "Z")])
        self.assertTrue(out["src_fanout_smb_rpc"].isna().all())
        self.assertEqual(out["src_flow_coverage"].tolist(), ["none", "none"])

    def test_missing_inputs_leave_the_columns_empty(self):
        uh = pd.DataFrame({"user_id": ["u"], "day": [2], "hour_of_day": [5], "primary_src_comp": ["A"]})
        out = fanout_so_far(self.root / "no_flows", self.root / "curated", uh)
        self.assertEqual(len(out), 1)
        self.assertTrue(out["src_fanout_smb_rpc"].isna().all())


if __name__ == "__main__":
    unittest.main()
