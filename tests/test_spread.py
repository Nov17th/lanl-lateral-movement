"""Check the spread tree rules on a small hand-made log. Run from the repo root: python -m unittest tests.test_spread"""
import random
import unittest

import duckdb
import pandas as pd

from analysis.spread import REMOTE_LOGON_SQL, build_tree, spread_tree, tree_events

H = 3600

# (hour, user, source host, destination host, event); S is the seed host, from hour 10
LOG = [
    (5, "u1", "S", "B", "LogOn"),     # before the start time: not followed
    (11, "u1", "S", "A", "LogOn"),    # hop 1: A
    (20, "u8", "S", "A", "LogOn"),    # another path to A: an edge, but A keeps its first logon
    (300, "u2", "S", "B", "LogOn"),   # hop 1 has no end time: B, 12 days later
    (12, "u6", "S", "X", "TGS"),      # not a logon: ignored
    (10.5, "u3", "A", "F", "LogOn"),  # from A before A was reached: not followed
    (12, "u3", "A", "C", "LogOn"),    # new edge 1 h after A was reached: hop 2, C
    (40, "u3", "A", "D", "LogOn"),    # new edge 29 h after: outside the 24 h window
    (1, "u4", "Z", "E", "LogOn"),     # u4 already reached E from Z ...
    (13, "u4", "A", "E", "LogOn"),    # ... so this logon to E is not a new edge: not followed
    (2, "u5", "G", "G", "LogOn"),     # u5 logs on at G itself; local logons do not count ...
    (14, "u5", "C", "G", "LogOn"),    # ... so this is a new edge, from a hop 2 host: needs hops=3
]


def tree_hosts(nodes):
    return {(r.host, r.hop) for r in nodes.itertuples()}


class SpreadTreeTests(unittest.TestCase):
    def setUp(self):
        self.con = duckdb.connect()
        self.con.execute("""CREATE TABLE clean_logon (time BIGINT, day BIGINT, src_user VARCHAR, src_comp VARCHAR,
                                                      dst_comp VARCHAR, auth_orient VARCHAR)""")
        self.con.executemany("INSERT INTO clean_logon VALUES (?, 1, ?, ?, ?, ?)",
                             [(int(h * H), u, s, d, e) for h, u, s, d, e in LOG])
        self.con.execute(f"CREATE TABLE remote_logon AS {REMOTE_LOGON_SQL}")

    def test_new_edge_flag(self):
        is_new = dict(self.con.execute("SELECT time, is_new FROM remote_logon").fetchall())
        self.assertTrue(is_new[11 * H])   # u1's first logon to A
        self.assertFalse(is_new[13 * H])  # u4 had already reached E from Z at hour 1
        self.assertTrue(is_new[14 * H])   # u5's local logon at G at hour 2 does not count
        self.assertNotIn(2 * H, is_new)   # local logons are not remote logons

    def test_host_seed(self):
        nodes, edges = spread_tree(self.con, "host", "S", 10 * H)
        self.assertEqual(tree_hosts(nodes), {("S", 0), ("A", 1), ("B", 1), ("C", 2), ("G", 3)})
        a = nodes.set_index("host").loc["A"]
        self.assertEqual((a.t_reached, a.src_comp, a.src_user), (11 * H, "S", "u1"))
        to_a = edges[edges.dst_comp == "A"].set_index("src_user")["in_tree"]
        self.assertTrue(to_a["u1"])
        self.assertFalse(to_a["u8"])

    def test_hops_and_window(self):
        nodes, _ = spread_tree(self.con, "host", "S", 10 * H, hops=2)
        self.assertNotIn(("G", 3), tree_hosts(nodes))
        nodes, _ = spread_tree(self.con, "host", "S", 10 * H, window_h=48)
        self.assertIn(("D", 2), tree_hosts(nodes))

    def test_user_seed(self):
        nodes, _ = spread_tree(self.con, "user", "u3", 0)
        self.assertEqual(tree_hosts(nodes), {("F", 1), ("C", 1), ("D", 1), ("G", 2)})


def make_remote_logon(log):
    """A connection with a remote_logon table from (hour, user, source, destination) logons."""
    con = duckdb.connect()
    con.execute("""CREATE TABLE clean_logon (time BIGINT, day BIGINT, src_user VARCHAR, src_comp VARCHAR,
                                              dst_comp VARCHAR, auth_orient VARCHAR)""")
    con.executemany("INSERT INTO clean_logon VALUES (?, 1, ?, ?, ?, 'LogOn')",
                    [(int(h * H), u, s, d) for h, u, s, d in log])
    con.execute(f"CREATE TABLE remote_logon AS {REMOTE_LOGON_SQL}")
    return con


class EarliestReachTests(unittest.TestCase):
    def test_a_host_keeps_its_earliest_reach(self):
        # Y is reached at hop 2 at hour 12 (A's new edge); S logs on to Y directly at hour 50, which changes nothing.
        con = make_remote_logon([(11, "u1", "S", "A"), (12, "u3", "A", "Y"), (13, "u3", "A", "C"),
                                 (50, "u1", "S", "Y"), (40, "u7", "Y", "Z"), (52, "u8", "Y", "W")])
        nodes, edges = spread_tree(con, "host", "S", 10 * H)
        y = nodes.set_index("host").loc["Y"]
        self.assertEqual((y.hop, y.t_reached, y.src_comp), (2, 12 * H, "A"))
        # Y passes the spread on for 24 h after it was first reached (hours 12 to 36): not at 40, nor at 52
        self.assertNotIn("Z", set(nodes.host))
        self.assertNotIn("W", set(nodes.host))
        later = edges[(edges.dst_comp == "Y") & (edges.hop == 1)]
        self.assertEqual(later["in_tree"].tolist(), [False])  # the hop-1 logon is kept as a later path

    def test_known_then_is_the_final_tree_cut_then(self):
        # The tree built from logons up to T equals the final tree cut at T, for random logs, windows and cuts.
        rng = random.Random(7)
        hosts, users = [f"H{i}" for i in range(12)], [f"u{i}" for i in range(6)]
        for _ in range(30):
            log = [(rng.uniform(0, 120), rng.choice(users), rng.choice(hosts), rng.choice(hosts)) for _ in range(80)]
            con = make_remote_logon(log)
            window = rng.choice([6, 24])
            full, _ = spread_tree(con, "host", "H0", 1, window_h=window)
            events = tree_events(con, "host", "H0", 1)
            for cut in range(5, 125, 10):
                then, _ = spread_tree(con, "host", "H0", 1, window_h=window, t_end=cut * H)
                expected = full[full.t_reached <= cut * H].reset_index(drop=True)
                pd.testing.assert_frame_equal(then, expected, check_dtype=False)
                kept, _ = build_tree(events, "host", "H0", 1, window_h=window, t_end=cut * H)  # events kept, cut later
                pd.testing.assert_frame_equal(kept, then, check_dtype=False)


if __name__ == "__main__":
    unittest.main()
