"""Check the V5 layout, replay steps and figure on a hand-made tree. Run from the repo root:
python -m unittest tests.test_spread_graph"""
import unittest

import pandas as pd

from dashboard import spread_data as sd
from dashboard.views.spread_graph import COLOR_BY, build_figure, tree_title

H = 3600


def toy_nodes():
    """Seed S reaches 15 hosts that go no further and one relay R, which reaches X and Y."""
    rows = [(1, f"L{i:02d}", 10 * H + i * H, "S", "u1", i % 2 == 0) for i in range(15)]
    rows += [(1, "R", 11 * H, "S", "u2", True), (2, "X", 12 * H, "R", "u3", True), (2, "Y", 13 * H, "R", "u3", True)]
    nodes = pd.DataFrame(rows, columns=["hop", "host", "t_reached", "src_comp", "src_user", "is_new"])
    nodes["n_logon"] = 1
    return nodes


class LayoutTests(unittest.TestCase):
    def test_leaves_become_a_block_and_relays_stay(self):
        shapes, members = sd.layout(toy_nodes(), "S")
        kinds = shapes.set_index("id")["kind"]
        self.assertEqual(kinds["S"], "root")
        self.assertEqual(kinds["R"], "host")
        self.assertEqual(kinds["block:S"], "block")
        self.assertNotIn("L00", kinds.index)
        # one dot per host, BLOCK_COLS to a row, filled in the order reached
        self.assertEqual(len(members), 15)
        self.assertEqual(members["y"].nunique(), 1)
        self.assertTrue(members.sort_values("x")["host"].is_monotonic_increasing)

    def test_parent_sits_between_its_children(self):
        y = sd.layout(toy_nodes(), "S")[0].set_index("id")["y"]
        self.assertEqual(y["R"], (y["X"] + y["Y"]) / 2)
        self.assertGreater(y["X"], y["Y"])  # reached earlier, drawn higher

    def test_show_every_host(self):
        shapes, members = sd.layout(toy_nodes(), "S", collapse_over=None)
        self.assertEqual((shapes["kind"] == "host").sum(), 18)
        self.assertTrue(members.empty)


class ReplayTests(unittest.TestCase):
    def test_frame_times(self):
        times = sd.frame_times(1, 10 * sd.DAY)
        self.assertEqual((times[0], times[-1]), (1, 10 * sd.DAY))
        self.assertLessEqual(len(times), 61)
        self.assertEqual(times[1] - times[0], 6 * H)

    def test_clock_and_cumulative(self):
        self.assertEqual(sd.clock(1), "day 1 00:00")
        self.assertEqual(sd.clock(sd.DAY + 17 * H + 54 * 60 + 1), "day 2 17:54")
        cum = sd.cumulative(toy_nodes())
        self.assertEqual(cum.groupby("hop")["hosts"].max().to_dict(), {1: 16, 2: 2})

    def test_figure(self):
        nodes = toy_nodes()
        shapes, members = sd.layout(nodes, "S")
        fig = build_figure(shapes, members, nodes, tree_title("host", "S", nodes), next(iter(COLOR_BY)))
        self.assertEqual(fig.layout.title.text, "S reached 18 hosts: 16 directly, 2 more through 1 relay host")
        self.assertEqual(len(fig.frames), len(sd.frame_times(10 * H, 24 * H)))
        self.assertTrue(all(len(f.data) == len(fig.data) == 5 for f in fig.frames))
        first_block = fig.frames[0].data[4].text  # only L00 is reached at the first step
        self.assertTrue(first_block[0].startswith("1 host that went no further"))
        last_block = fig.data[4].text
        self.assertTrue(last_block[0].startswith("15 hosts that went no further"))


if __name__ == "__main__":
    unittest.main()