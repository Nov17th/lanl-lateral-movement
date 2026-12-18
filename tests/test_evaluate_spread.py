"""Check the Q4 evaluation on hand-made labels and trees. Run from the repo root:
python -m unittest tests.test_evaluate_spread"""
import itertools
import unittest

import duckdb
import pandas as pd

from analysis import evaluate_spread as ev

H = 3600


def labels_and_auth():
    con = duckdb.connect()
    con.execute('CREATE TABLE redteam (time BIGINT, "user" VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, day BIGINT)')
    con.execute("CREATE TABLE auth (time BIGINT, src_user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR)")
    con.executemany("INSERT INTO redteam VALUES (?, ?, ?, ?, 1)", [
        (10, "u1", "S", "A"),  # in auth as labelled
        (10, "u1", "S", "A"),  # the same step twice, as the label file has some
        (20, "u2", "S", "B"),  # in auth at that second, account and source, but to C
        (30, "u3", "S", "D"),  # not in auth
        (40, "u4", "S", "E"),  # in auth as labelled, and to F at that second too
    ])
    con.executemany("INSERT INTO auth VALUES (?, ?, ?, ?)", [
        (10, "u1", "S", "A"), (20, "u2", "S", "C"), (31, "u3", "S", "D"), (30, "u9", "S", "D"), (40, "u4", "S", "E"),
        (40, "u4", "S", "F")])
    return con


class LabelTests(unittest.TestCase):
    def test_label_steps(self):
        steps = ev.label_steps(labels_and_auth())
        self.assertEqual(list(steps["match"]), [ev.SAME, ev.SAME, ev.OTHER, ev.NONE, ev.SAME])
        self.assertEqual(list(steps["auth_dst"].fillna("")), ["", "", "C", "", ""])

    def test_label_match(self):
        match = ev.label_match(ev.label_steps(labels_and_auth())).set_index("src_comp")
        self.assertEqual(match.loc["all", ["steps", ev.SAME, ev.OTHER, ev.NONE]].tolist(), [5, 3, 1, 1])

    def test_missed_targets(self):
        con = labels_and_auth()
        steps = ev.label_steps(con)
        nodes = pd.DataFrame({"host": ["A", "C", "E"]})
        n_targets, missed = ev.missed_targets(con, "S", 0, nodes, steps)
        self.assertEqual(n_targets, 4)
        missed = missed.set_index("target")
        self.assertEqual(list(missed.index), ["B", "D"])
        self.assertEqual((missed.loc["B", "auth_dst"], missed.loc["B", "auth_dst_in_tree"]), ("C", True))
        self.assertEqual((missed.loc["D", "auth_dst"], missed.loc["D", "auth_dst_in_tree"]), ("", False))


class AveragePrecisionTests(unittest.TestCase):
    def test_average_precision(self):
        self.assertAlmostEqual(ev.average_precision([True, False, True]), (1 + 2 / 3) / 2)
        self.assertEqual(ev.average_precision([False, True]), 0.5)
        self.assertIsNone(ev.average_precision([False, False]))

    def test_random_ap_is_the_mean_over_all_orders(self):
        for n, r in [(1, 1), (2, 1), (4, 2), (5, 1), (6, 4)]:
            orders = set(itertools.permutations([True] * r + [False] * (n - r)))
            mean = sum(ev.average_precision(o) for o in orders) / len(orders)
            self.assertAlmostEqual(ev.random_ap(n, r), mean, msg=(n, r))


def toy_tree():
    """Seed S reaches A (hour 1), B (hour 3) and relay R (hour 2), which reaches X (hour 4). Text columns have the
    type DuckDB gives them, as in a real tree."""
    return pd.DataFrame({"hop": [1, 1, 1, 2], "host": ["A", "R", "B", "X"], "t_reached": [1 * H, 2 * H, 3 * H, 4 * H],
                         "src_comp": ["S", "S", "S", "R"], "src_user": ["u"] * 4, "is_new": [False, True, True, True],
                         "n_logon": [1] * 4}).astype({"host": "string", "src_comp": "string", "src_user": "string"})


class CheckOrderTests(unittest.TestCase):
    def test_states(self):
        # B is labelled at hour 5; hours 6 and later change nothing, so they add no state
        states = ev.check_order_states(toy_tree(), 1 * H, {"B": 5 * H})
        self.assertEqual([len(s) for s in states], [1, 2, 3, 3, 3])
        self.assertEqual(states[2]["relay"].tolist(), [False, False, False])  # R becomes a relay once X is reached
        self.assertEqual(states[3]["host"].tolist(), ["R", "B", "A"])
        self.assertEqual(states[4]["relevant"].tolist(), [False, True, False])

    def test_hop1_groups(self):
        state = ev.check_order_states(toy_tree(), 1 * H, {"B": 5 * H})[-1]
        groups = ev.hop1_groups(state).set_index("group")
        self.assertEqual(groups.loc[["relay", "new edge", "old edge"], "hosts"].tolist(), [1, 1, 1])
        self.assertEqual(groups.loc[["relay", "new edge", "old edge"], "labelled"].tolist(), [0, 1, 0])

    def test_rankings(self):
        state = ev.check_order_states(toy_tree(), 1 * H, {"B": 5 * H, "A": 5 * H})[-1]
        self.assertEqual(ev.ranked(state, "V5 rule")["host"].tolist(), ["R", "B", "A"])
        self.assertEqual(ev.ranked(state, "earliest first")["host"].tolist(), ["A", "R", "B"])
        self.assertEqual(ev.ranked(state, "old edges first, then earliest")["host"].tolist(), ["A", "R", "B"])
        n, result = ev.check_order_ap([state])
        self.assertEqual(n, 1)
        self.assertAlmostEqual(result["V5 rule"], (1 / 2 + 2 / 3) / 2)
        self.assertAlmostEqual(result["earliest first"], (1 + 2 / 3) / 2)


if __name__ == "__main__":
    unittest.main()
