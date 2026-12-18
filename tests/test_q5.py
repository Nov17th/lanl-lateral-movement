"""Check the Q5 SQL on tiny made-up tables: fan-out ports and counting, rank with ties, days outside 1-23, the groups."""

import unittest
from pathlib import Path

import duckdb

PIPELINE = Path(__file__).resolve().parent.parent / "pipeline"


def run_sql(con, path):
    con.execute(path.read_text(encoding="utf-8"))


class HostDayFanoutTests(unittest.TestCase):
    """pipeline/curated/02_host_day.sql: the fan-out column that Q5 ranks."""

    def host_day(self, flows, coverage):
        con = duckdb.connect()
        con.execute("CREATE TABLE cur_day AS SELECT 5::BIGINT AS day")
        con.execute(f"CREATE TABLE flow_coverage AS SELECT 5::BIGINT AS day, '{coverage}' AS flow_coverage")
        con.execute("CREATE TABLE edge_day (src_comp VARCHAR, dst_comp VARCHAR, src_user VARCHAR, n_logon BIGINT, is_local BOOLEAN)")
        con.execute("INSERT INTO edge_day VALUES ('A', 'B', 'U1', 3, false), ('Z', 'A', 'U2', 1, false)")
        con.execute("CREATE TABLE flows_day (src_comp VARCHAR, dst_comp VARCHAR, dst_port VARCHAR)")
        for row in flows:
            con.execute("INSERT INTO flows_day VALUES (?, ?, ?)", row)
        run_sql(con, PIPELINE / "curated" / "02_host_day.sql")
        return {r[0]: r[1:] for r in con.execute("SELECT host, n_flows_out, fanout_smb_rpc FROM host_day").fetchall()}

    def test_only_ports_135_139_445_count(self):
        flows = [("A", "D1", "445"), ("A", "D2", "139"), ("A", "D3", "135"), ("A", "D4", "80"), ("A", "D5", "443")]
        self.assertEqual(self.host_day(flows, "full")["A"], (5, 3))

    def test_a_destination_reached_many_times_counts_once(self):
        flows = [("A", "D1", "445"), ("A", "D1", "445"), ("A", "D1", "139"), ("A", "D2", "445")]
        self.assertEqual(self.host_day(flows, "full")["A"], (4, 2))

    def test_host_without_flows_has_fanout_zero_on_a_covered_day(self):
        self.assertEqual(self.host_day([("A", "D1", "445")], "full")["B"], (0, 0))

    def test_day_without_flows_is_null_not_zero(self):
        self.assertEqual(self.host_day([], "none")["A"], (None, None))


class RankTests(unittest.TestCase):
    """pipeline/q5/01_rank.sql."""

    def ranks(self, rows):
        """rows: (day, host, coverage, n_flows_out, fanout). Returns {(day, host): (rank_all, rank_active)}."""
        con = duckdb.connect()
        con.execute("CREATE TABLE host_day (day BIGINT, host VARCHAR, flow_coverage VARCHAR, n_flows_out BIGINT, fanout_smb_rpc BIGINT)")
        con.executemany("INSERT INTO host_day VALUES (?, ?, ?, ?, ?)", rows)
        run_sql(con, PIPELINE / "q5" / "01_rank.sql")
        return {(d, h): (a, b) for d, h, a, b in con.execute("SELECT day, host, rank_all, rank_active FROM host_day_rank").fetchall()}

    def test_ties_share_the_lowest_rank(self):
        rows = [(1, h, "full", 1, f) for h, f in zip("ABCDE", [0, 0, 1, 1, 5])]
        got = self.ranks(rows)
        self.assertEqual([got[1, h][0] for h in "ABCDE"], [0.0, 0.0, 0.5, 0.5, 1.0])

    def test_rank_is_inside_the_day(self):
        rows = [(1, "A", "full", 1, 0), (1, "B", "full", 1, 9), (2, "A", "full", 1, 9), (2, "B", "full", 1, 0)]
        got = self.ranks(rows)
        self.assertEqual((got[1, "B"][0], got[2, "A"][0]), (1.0, 1.0))

    def test_days_24_and_later_get_no_rank_even_with_fanout(self):
        rows = [(23, "A", "partial", 1, 2), (23, "B", "partial", 1, 0), (24, "A", "sparse", 1, 7), (30, "A", "sparse", 1, 0)]
        self.assertEqual(sorted(d for d, _ in self.ranks(rows)), [23, 23])

    def test_sparse_or_null_fanout_is_not_ranked(self):
        rows = [(5, "A", "sparse", 1, 3), (5, "B", "none", None, None), (5, "C", "full", 1, 3), (5, "D", "full", 1, 0)]
        self.assertEqual(sorted(h for _, h in self.ranks(rows)), ["C", "D"])

    def test_rank_active_ignores_hosts_without_flows(self):
        # A has no flow: fan-out 0 and no rank_active. Among B (0), C (2) and D (5) the ranks are 0, 0.5, 1.
        rows = [(1, "A", "full", 0, 0), (1, "B", "full", 4, 0), (1, "C", "full", 4, 2), (1, "D", "full", 4, 5)]
        got = self.ranks(rows)
        self.assertIsNone(got[1, "A"][1])
        self.assertEqual([got[1, h][1] for h in "BCD"], [0.0, 0.5, 1.0])
        self.assertEqual(got[1, "A"][0], 0.0)   # rank_all counts it with fan-out 0


class GroupTests(unittest.TestCase):
    """pipeline/q5/02_groups.sql."""

    def build(self, redteam, alerts, hosts):
        con = duckdb.connect()
        con.execute("CREATE TABLE host_day_rank (day INTEGER, host VARCHAR, flow_coverage VARCHAR, n_flows_out BIGINT, "
                    "fanout_smb_rpc BIGINT, rank_all DOUBLE, rank_active DOUBLE)")
        con.executemany("INSERT INTO host_day_rank VALUES (?, ?, ?, 1, ?, ?, ?)", hosts)
        con.execute("CREATE TABLE redteam (day BIGINT, src_comp VARCHAR)")
        con.executemany("INSERT INTO redteam VALUES (?, ?)", redteam)
        con.execute("CREATE TABLE alerts (day INTEGER, primary_src_comp VARCHAR, score_full FLOAT, user_id VARCHAR, is_redteam BOOLEAN)")
        if alerts:
            con.executemany("INSERT INTO alerts VALUES (?, ?, ?, ?, ?)", alerts)
        run_sql(con, PIPELINE / "q5" / "02_groups.sql")
        return con

    def members(self, con, grp):
        return sorted(con.execute("SELECT day, host FROM group_member WHERE grp = ?", [grp]).fetchall())

    def test_main_host_other_hosts_and_off_days(self):
        redteam = [(2, "M")] * 5 + [(3, "M")] * 3 + [(4, "O")] + [(27, "M")] * 2   # M has the most steps; day 27 is outside 1-23
        hosts = [(d, h, "full", 0, 0.5, 0.5) for d in (1, 2, 3, 4) for h in ("M", "O", "X")]
        con = self.build(redteam, [], hosts)
        self.assertEqual(self.members(con, "redteam_main_host"), [(2, "M"), (3, "M")])
        self.assertEqual(self.members(con, "redteam_other_hosts"), [(4, "O")])
        self.assertEqual(self.members(con, "redteam_main_host_off"), [(1, "M"), (4, "M")])
        self.assertEqual(self.members(con, "redteam_other_hosts_off"), [(1, "O"), (2, "O"), (3, "O")])

    def test_alert_group_skips_redteam_and_days_outside_4_to_23_and_keeps_20_per_day(self):
        alerts = [(5, f"H{i}", 100.0 - i, f"U{i}", False) for i in range(25)]          # 25 alerts on day 5: top 20 only
        alerts += [(5, "RT", 999.0, "UR", True), (3, "EARLY", 50.0, "UE", False), (24, "LATE", 50.0, "UL", False)]
        alerts += [(6, "H0", 10.0, "UA", False), (6, "H0", 9.0, "UB", False)]          # same host twice on a day counts once
        hosts = [(5, f"H{i}", "full", 0, 0.1, 0.1) for i in range(25)] + [(6, "H0", "full", 0, 0.1, 0.1)]
        con = self.build([(1, "M")], alerts, hosts)
        got = self.members(con, "alert_top20")
        self.assertEqual(got, sorted([(5, f"H{i}") for i in range(20)] + [(6, "H0")]))

    def test_summary_shares_and_all_row(self):
        hosts = [(1, "A", "full", 0, 0.0, None), (1, "B", "full", 3, 0.5, 0.5), (1, "C", "full", 9, 1.0, 1.0),
                 (20, "A", "partial", 0, 0.0, None), (20, "C", "partial", 0, 0.0, None)]
        redteam = [(1, "C"), (1, "C"), (20, "C"), (21, "C"), (22, "A")]   # C has the most steps; day 21: C has no rank row
        con = self.build(redteam, [], hosts)
        rows = {(g, c): (m, r, share) for g, c, m, r, share in con.execute(
            "SELECT grp, flow_coverage, member_days, ranked_days, share_rank_all_ge_95 FROM group_summary").fetchall()}
        self.assertEqual(rows["redteam_main_host", "full"], (1, 1, 1.0))
        self.assertEqual(rows["redteam_main_host", "partial"], (1, 1, 0.0))
        self.assertEqual(rows["redteam_main_host", "no_rank"], (1, 0, None))   # nothing to share: NULL, not 0
        self.assertEqual(rows["redteam_main_host", "all"][:2], (3, 2))
        self.assertEqual(rows["all_hosts", "all"][:2], (5, 5))


if __name__ == "__main__":
    unittest.main()
