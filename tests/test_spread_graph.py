"""Check the V5 layout, check order, time handling and figure on a hand-made tree. Run from the repo root:
python -m unittest tests.test_spread_graph"""
import re
import unittest
from unittest import mock

import pandas as pd

from dashboard import spread_data as sd
from dashboard.views.spread_graph import (EVALUATION, HOPS, PRIORITY, _notes, _strip_axis, _tree_px, _y_range,
                                          accounts_table, build_figure, check_table, heading, moment, tree_subtitle,
                                          tree_title)

H = 3600
LATER = 3 * 86400  # a Now when every toy host's 24 h window has closed


def layout(nodes, root, collapse_over=12):
    """sd.layout with a block from 13 leaves, so the 15 leaves of the toy tree make one."""
    return sd.layout(nodes, root, collapse_over)


def toy_nodes():
    """Seed S reaches 15 hosts that go no further and one relay R, which reaches X and Y."""
    rows = [(1, f"L{i:02d}", 10 * H + i * H, "S", "u1", i % 2 == 0) for i in range(15)]
    rows += [(1, "R", 11 * H, "S", "u2", True), (2, "X", 12 * H, "R", "u3", True), (2, "Y", 13 * H, "R", "u3", True)]
    nodes = pd.DataFrame(rows, columns=["hop", "host", "t_reached", "src_comp", "src_user", "is_new"])
    nodes["n_logon"] = 1
    return nodes


class LayoutTests(unittest.TestCase):
    def test_leaves_become_a_block_and_relays_stay(self):
        shapes, members = layout(toy_nodes(), "S")
        kinds = shapes.set_index("id")["kind"]
        self.assertEqual(kinds["S"], "root")
        self.assertEqual(kinds["R"], "host")
        self.assertEqual(kinds["block:S"], "block")
        self.assertNotIn("L00", kinds.index)
        # one dot per host, BLOCK_COLS to a row, filled in the order reached
        self.assertEqual(len(members), 15)
        self.assertEqual(members["y"].nunique(), 1)
        self.assertTrue(members.sort_values("x")["host"].is_monotonic_increasing)

    def test_whole_block_is_inside_the_chart(self):
        rows = [(1, f"L{i:03d}", i, "S", "u1", True) for i in range(385)]
        nodes = pd.DataFrame(rows, columns=["hop", "host", "t_reached", "src_comp", "src_user", "is_new"])
        shapes, members = layout(nodes, "S")
        low, high = _y_range(shapes)
        self.assertEqual(members["y"].nunique(), 20)  # 385 dots, 20 to a row
        self.assertTrue(low <= members["y"].min() and members["y"].max() <= high)
        block = shapes.set_index("id").loc["block:S"]
        self.assertEqual((block["top"], block["bottom"]), (members["y"].max(), members["y"].min()))

    def test_label_of_a_small_block_is_inside_the_chart(self):
        """A one-row block whose label runs to four lines: the tree reaches down far enough for all of them."""
        order = sd.check_order(toy_nodes(), LATER)  # 15 leaves, 8 by a first logon and 7 not: one row, 4 lines
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        label_y, label = fig.data[9].y[0], fig.data[9].text[0]
        lines = label.count("<br>") + 1
        self.assertEqual(lines, 4)
        low = fig.layout.yaxis.range[0]
        self.assertLessEqual(low, label_y - lines * 16 / sd.ROW_PX)  # every line above the bottom edge

    def test_block_label_fits_and_dots_stay_apart(self):
        """A tree that is one block in its last column: the x range widens so the label fits beside the block on the
        narrowest plot, and the block widens with it so its dots stay DOT_PX apart there."""
        nodes = toy_nodes().query("hop == 1 and host != 'R'")  # 15 leaves, no hop 2: the block is the last column
        order = sd.check_order(nodes, LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        low, high = fig.layout.xaxis.range
        px = sd.PLOT_PX / (high - low)  # pixels per hop on the narrowest plot
        dots = sorted(set(fig.data[5].x) | set(fig.data[6].x))
        self.assertAlmostEqual(min(b - a for a, b in zip(dots, dots[1:])) * px, sd.DOT_PX)
        label_x, label = fig.data[9].x[0], fig.data[9].text[0]
        width = max(len(re.sub(r"<[^>]+>", "", line)) for line in label.split("<br>")) * 6.0
        self.assertLessEqual((label_x - low) * px + width, sd.PLOT_PX)

    def test_subtrees_stand_apart(self):
        nodes = toy_nodes()
        extra = pd.DataFrame([(1, "Q", 11 * H + 1, "S", "u2", True, 1), (2, "Z", 12 * H + 1, "Q", "u3", True, 1)],
                             columns=nodes.columns)
        y = layout(pd.concat([nodes, extra], ignore_index=True), "S")[0].set_index("id")["y"]
        self.assertAlmostEqual(y["Y"] - y["X"], -1)  # children of one parent: one row apart
        self.assertAlmostEqual(y["Y"] - y["Z"], 1 + sd.GROUP_GAP)  # different parents: one row and a gap

    def test_the_alerted_host_sits_on_its_first_child_row(self):
        """The start of the tree is on the first screen however tall the tree is: the root is on the row of its first
        child, while every other parent stays level with the middle of its children."""
        shapes = layout(toy_nodes(), "S")[0]
        y = shapes.set_index("id")["y"]
        self.assertEqual(y["S"], y["R"])  # level with its first child, the top host of hop 1
        self.assertEqual(y["R"], (y["X"] + y["Y"]) / 2)  # which stays level with the middle of its own children
        nodes = pd.DataFrame({"host": [f"H{i}" for i in range(30)], "hop": 1, "src_comp": "S", "src_user": "U",
                              "t_reached": range(30), "is_new": True, "n_logon": 1})
        shapes, members = layout(nodes, "S", collapse_over=25)  # only a block under the root: its top row
        self.assertEqual(shapes.set_index("id")["y"]["S"], members["y"].max())

    def test_parent_sits_between_its_children(self):
        y = layout(toy_nodes(), "S")[0].set_index("id")["y"]
        self.assertEqual(y["R"], (y["X"] + y["Y"]) / 2)
        self.assertGreater(y["X"], y["Y"])  # reached earlier, drawn higher

    def test_show_every_host(self):
        shapes, members = layout(toy_nodes(), "S", collapse_over=None)
        self.assertEqual((shapes["kind"] == "host").sum(), 18)
        self.assertTrue(members.empty)


class TimeTests(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(sd.clock(1), "day 1 00:00")
        self.assertEqual(sd.clock(sd.DAY + 17 * H + 54 * 60 + 1), "day 2 17:54")

    def test_alert_time(self):
        t = sd.DAY + 17 * H + 54 * 60 + 1  # an alert at day 2 17:54
        self.assertEqual(moment(sd.raised_at(t)), "day 2 18:00")  # raised once its hour is over
        self.assertEqual(moment(sd.raised_at(2 * sd.DAY)), "end of day 2")  # a step in the day's last second
        self.assertEqual(sd.raised_at(2 * sd.DAY - 3599), 2 * sd.DAY)  # or in the first second of its last hour
        with mock.patch.object(sd, "ALERT_EVERY", sd.DAY):  # a detector that scores a whole day at once
            self.assertEqual(moment(sd.raised_at(t)), "end of day 2")
        self.assertEqual(sd.clock(sd.start_of(t)), "day 1 17:54")  # the tree starts one window (24 h) before it
        self.assertEqual(sd.start_of(H), 1)
        self.assertEqual((moment(2 * sd.DAY), moment(2 * sd.DAY + 6 * H)), ("end of day 2", "day 3 06:00"))

    def test_day_labels_sit_under_their_own_tick(self):
        """A label marks the start of its day, under a longer tick; each other day begins at a short light tick."""
        axis = _strip_axis(sd.DAY + 1, 10 * sd.DAY)  # days 2 to 10: a label each
        self.assertEqual(axis["tickvals"][:2], [2, 3])  # where day 2 and day 3 begin
        self.assertEqual(axis["ticktext"][:2], ["day 2", "day 3"])
        self.assertEqual(axis["ticks"], "outside")
        self.assertGreater(axis["ticklen"], axis["minor"]["ticklen"])
        self.assertEqual((axis["minor"]["tick0"], axis["minor"]["dtick"]), (1, 1))
        axis = _strip_axis(sd.DAY - 6 * H + 1, 38 * sd.DAY)  # from day 1 18:00, labels every 5 days
        self.assertEqual(axis["tickvals"], [5, 10, 15, 20, 25, 30, 35])
        self.assertTrue(all(v == int(v) for v in axis["tickvals"]))  # on a day's start, never between two
        start = 3 * sd.DAY + 12 * H + 1  # day 4 12:00: day 4 began before the strip, so it has no label
        self.assertEqual(_strip_axis(start, start - 1 + 4 * sd.DAY)["tickvals"][0], 5)

    def test_long_spans_label_round_days(self):
        axis = _strip_axis(sd.DAY - 6 * H + 1, 58 * sd.DAY)  # from day 1 18:00 to the end of the data
        self.assertEqual(axis["ticktext"][:3], ["day 10", "day 20", "day 30"])  # at most 10 labels
        axis = _strip_axis(sd.DAY + 1, 29 * sd.DAY)  # days 2 to 29
        self.assertEqual(axis["ticktext"], ["day 5", "day 10", "day 15", "day 20", "day 25"])

    def test_hour_ticks_mark_moments(self):
        axis = _strip_axis(sd.DAY + 1, 2 * sd.DAY)  # day 2
        self.assertEqual(axis["ticktext"][:3], ["day 2", "03:00", "06:00"])
        self.assertEqual(axis["ticktext"][-1], "day 3")
        self.assertEqual(axis["tickvals"][0], 2.0)  # 00:00 on day 2, where the day begins

    def test_every_span_gets_ticks(self):
        start = sd.DAY + 1
        for hours in list(range(1, 24 * 4)) + list(range(24 * 4, 24 * 57 + 1, 7)):  # 1 h to the whole data
            axis = _strip_axis(start, start - 1 + hours * H)
            self.assertTrue(1 <= len(axis["tickvals"]) <= 17, hours)

    def test_open_hosts(self):
        now = 40 * H  # hosts reached after hour 16 can still pass the spread on
        order = sd.check_order(toy_nodes()[lambda d: d["t_reached"] <= now], now)
        still = order.loc[order["open"], "host"]
        self.assertEqual(sorted(still), [f"L{i:02d}" for i in range(7, 15)])
        self.assertIn("can still spread until day 2 16:59", order.set_index("host")["why"]["L07"])
        self.assertFalse(sd.check_order(toy_nodes())["open"].any())  # no Now: nothing is open


class CheckOrderTests(unittest.TestCase):
    def test_tiers_and_order(self):
        order = sd.check_order(toy_nodes())
        self.assertEqual(list(order["host"][:3]), ["R", "Y", "X"])  # the relay, then what it reached, newest first
        why = order.set_index("host")["why"]
        self.assertEqual((why["R"], why["X"]), ("spread on to 2 hosts", "reached from R"))
        tiers = order.set_index("host")["tier"]
        self.assertEqual((tiers["L00"], tiers["L01"]), (3, 4))  # a first logon there before existing access
        self.assertTrue(order["tier"].is_monotonic_increasing)
        self.assertTrue(order.loc[order["tier"] == 3, "t_reached"].is_monotonic_decreasing)

    def test_relays_with_more_behind_them_first(self):
        nodes = toy_nodes()
        extra = pd.DataFrame([(1, "Q", 9 * H, "S", "u2", True, 1), (2, "Z", 12 * H + 1, "Q", "u3", True, 1)],
                             columns=nodes.columns)
        order = sd.check_order(pd.concat([nodes, extra], ignore_index=True))
        self.assertEqual(list(order["host"][:2]), ["R", "Q"])  # R reached 2 hosts, Q one

    def test_check_table_starts_with_the_alert(self):
        table = check_table(sd.check_order(toy_nodes()), "host", "S", 10 * H)
        self.assertEqual(list(table["Host"][:2]), ["S", "R"])
        self.assertEqual(list(table.columns[:4]), ["#", "Host", "Why", "Reached"])
        self.assertEqual(list(table["#"][:2]), [1, 2])
        self.assertEqual(len(table), 19)
        # the alerted host was not 'reached': its row says where the tree starts instead
        self.assertEqual(table["Why"][0], "the alerted host; the tree starts at day 1 09:59, 24 h before the alert")
        self.assertEqual(table["Reached"][0], "")
        self.assertEqual(table["Reached"][1], "day 01 10:59")  # two-digit day, so the column sorts by time

    def test_accounts_on_paths_to_check_first_come_first(self):
        table = accounts_table(sd.check_order(toy_nodes())).set_index("Account")
        self.assertEqual(list(table.index), ["u3", "u2", "u1"])  # u3 reached X and Y, u2 reached R
        self.assertEqual(table.loc["u3", "Hosts to check first"], 2)
        self.assertEqual(table.loc["u1", "Hosts reached"], 15)

    def test_one_hop_is_not_offered(self):
        self.assertNotIn(1, HOPS)  # the hosts the spread went on from are known only from the next hop


class CheckOrderLayoutTests(unittest.TestCase):
    def test_tree_reads_in_check_order(self):
        nodes = toy_nodes()
        extra = pd.DataFrame([(1, "Q", 9 * H, "S", "u2", True, 1), (2, "Z", 12 * H + 1, "Q", "u3", True, 1)],
                             columns=nodes.columns)
        order = sd.check_order(pd.concat([nodes, extra], ignore_index=True))
        y = layout(order, "S")[0].set_index("id")["y"]
        self.assertGreater(y["R"], y["Q"])  # R reached 2 hosts, Q one: R on top though Q was reached first
        self.assertGreater(y["Y"], y["X"])  # the list puts the newest first: Y above X

    def test_tree_rows_follow_the_list_exactly(self):
        order = sd.check_order(toy_nodes())
        shapes, members = layout(order, "S", collapse_over=None)
        y = shapes[shapes["kind"] == "host"].set_index("id")["y"]
        siblings = [h for h in order["host"] if h in y.index and h not in ("X", "Y")]  # children of S
        self.assertEqual(siblings, sorted(siblings, key=lambda h: -y[h]))

    def test_block_groups_dots_by_check_order(self):
        order = sd.check_order(toy_nodes())
        members = layout(order, "S")[1].merge(order[["host", "tier"]], on="host")
        tiers = members.sort_values(["y", "x"], ascending=[False, True])["tier"].tolist()  # reading order
        self.assertEqual(tiers, sorted(tiers))  # all first logons (tier 3), then the rest (tier 4)


class FigureTests(unittest.TestCase):
    def test_figure(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER, PRIORITY)
        title, subtitle = tree_title("host", "S", order, LATER), tree_subtitle(order)
        # as of Now, not a forecast: the start host can reach new hosts later, so not "stopped"
        self.assertEqual(title, "By end of day 3, S had reached 18 hosts; the spread went on through 1 of them, "
                                "no further than hop 2")
        self.assertIn("Check first</b></span>: the one host it went through and the 2 hosts it reached. 2 accounts "
                      "were used on these paths.", subtitle)
        self.assertNotIn("·", subtitle + title)  # sentences, not dots
        self.assertIsNone(fig.layout.title.text)  # page text above the chart instead (heading), so it wraps
        self.assertEqual(fig.layout.margin.t, 30)  # the column headers only
        self.assertEqual(len(fig.frames), 0)  # no replay: a replay would show hosts before they were known
        n = len(fig.data)  # 3 lines and the start, 3 groups, rings, names, block labels, strip line, dots
        self.assertEqual(n, 12)
        self.assertEqual(fig.data[4].name, "Check first: on a path that went further")
        self.assertEqual(len(fig.data[7].x), 0)  # no ring: every window has closed
        block = fig.data[9].text[0]
        self.assertTrue(block.startswith("15 hosts that went<br>no further, one dot each"))
        self.assertIn("#929cab'>●</span> 8 by a first logon there", block)  # each line in its dots' colour and shape
        self.assertIn("#c3cad4'>■</span> 7 logged on there before", block)
        self.assertEqual(sorted(fig.data[8].text), ["R", "X", "Y"])
        bracket = [y for y in fig.data[2].y if y is not None]
        self.assertEqual((max(bracket), min(bracket)), (members["y"].max(), members["y"].min()))
        line = fig.data[10]  # the strip: a step of one per host, from the tree's start, flat up to now
        self.assertEqual(line.line.shape, "hv")
        self.assertEqual((list(line.y)[0], list(line.y)[-1], len(line.y)), (0, 18, 20))
        self.assertEqual((line.x[0], line.x[-1]), (sd.to_day(1), sd.to_day(LATER)))
        self.assertIsNone(line.fill)  # a line: the area under a running count stands for nothing
        self.assertEqual(fig.layout.yaxis2.ticktext, ("0", "18 hosts"))  # from 0, up to the hosts reached
        self.assertEqual(len(fig.data[11].x), 3)  # a dot for each host to check first: R, X and Y
        self.assertTrue(all(0 < y <= 18 for y in fig.data[11].y))  # on the line, never below it

    def test_hosts_that_can_still_spread(self):
        now = 40 * H  # hosts reached after hour 16 can still spread: L07 to L14
        order = sd.check_order(toy_nodes(), now)
        shapes, members = layout(order, "S")
        title = tree_title("host", "S", order, now)
        fig = build_figure(shapes, members, order, 1, now)
        self.assertTrue(title.startswith("By day 2 16:00, S had reached 18 hosts, 8 of them in the last 24 h;"))
        self.assertTrue(title.endswith("the spread went on through 1 of them so far"))
        self.assertTrue(tree_subtitle(order).endswith("◯</span> can still spread (reached in the last 24 h)."))
        self.assertEqual(len(fig.data[7].x), 8)  # a ring on each
        self.assertTrue(fig.data[9].text[0].startswith("15 hosts with no spread<br>from them yet, one dot each"))
        self.assertIn("◯</span> 8 can still spread (last 24 h)", fig.data[9].text[0])

    def test_no_rings_when_every_host_can_still_spread(self):
        now = 30 * H  # every toy host was reached less than 24 h before
        order = sd.check_order(toy_nodes(), now)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, now)
        self.assertEqual(len(fig.data[7].x), 0)  # a mark on every host would single out none
        self.assertNotIn("can still spread", tree_subtitle(order))  # no rings, so no legend for them
        self.assertTrue(tree_title("host", "S", order, now).startswith(  # the title says it instead
            "By day 2 06:00, S had reached 18 hosts in the last 24 h;"))
        # unless the tree itself is younger than 24 h: then every host is recent and saying so adds nothing
        self.assertTrue(tree_title("host", "S", order, now, start=now - 20 * H).startswith(
            "By day 2 06:00, S had reached 18 hosts;"))
        self.assertNotIn("◯", fig.data[9].text[0])

    def test_evaluation_mode(self):
        order = sd.check_order(toy_nodes(), LATER)
        subtitle = tree_subtitle(order, {"X", "R", "Q"}, labelled={"X", "R", "L00"}, seed="S")
        self.assertTrue(subtitle.endswith("3 of the 18 hosts reached are red team targets. The tree found 2 of "
                                          "the 3 hosts the red team had reached from S."))
        found_all = tree_subtitle(order, {"X", "R"}, labelled={"X", "R"}, seed="S")
        self.assertIn("The tree found both hosts the red team had reached from S.", found_all)
        self.assertIn("The tree found the one host the red team had reached from S.",
                      tree_subtitle(order, {"X"}, labelled={"X"}, seed="S"))
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER, EVALUATION, labelled={"X", "R", "L00"})
        self.assertEqual(len(fig.data), 11)  # two groups instead of three
        self.assertEqual(len(fig.data[10].x), 0)  # no dots on the strip: they belong to the check order
        self.assertEqual([fig.data[k].name for k in (4, 5)], ["Red team targets", "Not labelled"])
        self.assertEqual(set(fig.data[4].marker.symbol) | set(fig.data[5].marker.symbol), {"circle"})
        self.assertIn("1 red team target<br>", fig.data[8].text[0])  # one target: singular
        notes = _notes(order, 2, 0, {"X", "R", "L00"}, {"X", "R", "Q"})
        self.assertTrue(notes.endswith("Not reached: Q."))
        # a target the tree reached past the hops drawn is found, not missed
        notes = _notes(order, 2, 1, {"X", "R", "L00"}, {"X", "R", "Q"}, reached_all=set(order["host"]) | {"Q"})
        self.assertNotIn("Not reached", notes)
        self.assertIn("The tree found all 3 hosts", tree_subtitle(order, {"X", "R", "Q"}, labelled={"X"}, seed="S",
                                                                  reached_all=set(order["host"]) | {"Q"}))

    def test_what_an_alert_flags(self):
        from dashboard.views.spread_graph import _flagged
        t = sd.DAY + 17 * H + 1  # the first second of day 2 17:00, as the alert queue passes it
        self.assertEqual(_flagged(t, "hour"), "the hour from day 2 17:00 to day 2 18:00")
        self.assertEqual(_flagged(t + 54 * 60, "step"), "the step at day 2 17:54")

    def test_short_history_note(self):
        """In the data's first days, a "first logon" is often only the first one in the data: say so."""
        order = sd.check_order(toy_nodes(), LATER)
        self.assertIn("The data begins on day 1", _notes(order, 2, 0, None, None, start=1))
        self.assertIn("before day 4", _notes(order, 2, 0, None, None, start=3 * sd.DAY))
        self.assertNotIn("The data begins", _notes(order, 2, 0, None, None, start=3 * sd.DAY + 1))

    def test_root_hover_names_the_alert(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        self.assertEqual(build_figure(shapes, members, order, 1, LATER).data[3].hovertext, ("The alerted host",))
        fig = build_figure(shapes, members, order, 1, LATER, seed_type="user")
        self.assertEqual(fig.data[3].hovertext, ("The alerted account",))

    def test_no_further_spread(self):
        order = sd.check_order(toy_nodes().query("hop == 1 and host != 'R'"), LATER)
        self.assertEqual(tree_title("host", "S", order, LATER),
                         "By end of day 3, S had reached 15 hosts; none of them spread further")
        self.assertTrue(tree_subtitle(order).startswith("Start with the "))
        self.assertTrue(tree_subtitle(order).endswith("</span> 8 hosts reached by a first logon there. 1 account was "
                                                      "used."))

    def test_strip_keeps_its_shape_as_the_clock_moves_on(self):
        """The line known at an earlier moment is the later line cut there: no bin width, nothing redrawn."""
        nodes = pd.DataFrame([(1, f"H{k:02d}", k * H + 1, "S", "u1", True, 1) for k in range(70)],
                             columns=toy_nodes().columns)
        lines = {}
        for now in (40 * H, 70 * H):
            order = sd.check_order(nodes[nodes["t_reached"] <= now], now)
            shapes, members = layout(order, "S")
            lines[now] = build_figure(shapes, members, order, 1, now).data[10]
        early, late = lines[40 * H], lines[70 * H]
        steps = len(early.x) - 1  # every point but the flat end at `now`
        self.assertEqual(list(early.x[:steps]), list(late.x[:steps]))
        self.assertEqual(list(early.y[:steps]), list(late.y[:steps]))

    def test_hosts_to_check_first_sit_on_their_steps(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        line, dots = fig.data[10], fig.data[11]
        steps = set(zip(line.x, line.y))  # the corners of the line
        self.assertEqual(len(dots.x), 3)  # R, X and Y
        self.assertTrue(all((x, y) in steps for x, y in zip(dots.x, dots.y)))  # each at the top of a step
        self.assertEqual(len(set(dots.y)), 3)  # each on a step of its own, ties included
        label = next(a.text for a in fig.layout.annotations if "Running total" in a.text)
        self.assertTrue(label.endswith("marks the step of each host to check first."))  # the count: the subtitle

    def test_last_24_h_shaded_only_after_the_first_day(self):
        nodes = toy_nodes()
        order = sd.check_order(nodes, LATER)
        shapes, members = layout(order, "S")
        late = build_figure(shapes, members, order, 1, LATER)  # 72 h after the tree started
        bands = [s for s in late.layout.shapes if s.type == "rect"]
        self.assertEqual(len(bands), 1)
        self.assertIn("shaded: the last 24 h", [a.text for a in late.layout.annotations])
        self.assertEqual((bands[0].x0, bands[0].x1), (sd.to_day(LATER - sd.WINDOW), sd.to_day(LATER)))
        order = sd.check_order(nodes[nodes["t_reached"] <= 30 * H], 30 * H)
        shapes, members = layout(order, "S")
        early = build_figure(shapes, members, order, 1, 30 * H)  # the last 24 h would be most of the strip
        self.assertFalse([s for s in early.layout.shapes if s.type == "rect"])

    def test_the_strip_has_a_top(self):
        """A line at the top count across the strip, as the zero line is at the bottom: the strip's top is visible and
        "N hosts" marks a line, and its label stands apart above it."""
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        top = [s for s in fig.layout.shapes if s.type == "line"]
        self.assertEqual(len(top), 1)
        self.assertEqual((top[0].xref, top[0].yref, top[0].x0, top[0].x1, top[0].y0, top[0].y1),
                         ("x2 domain", "y2 domain", 0, 1, 1, 1))
        self.assertEqual(fig.layout.yaxis2.ticktext[-1], f"{len(order)} hosts")
        label = next(a for a in fig.layout.annotations if "Running total" in a.text)
        self.assertGreaterEqual(label.yshift, 12)

    def test_rows_are_the_same_height_in_a_small_tree(self):
        """No floor on the tree's height: a tree of two hosts has its rows ROW_PX apart, as a big tree does."""
        order = sd.check_order(toy_nodes().iloc[:2], LATER)
        shapes, members = layout(order, "S")
        low, high = _y_range(shapes)
        self.assertEqual(_tree_px(shapes), round(sd.ROW_PX * (high - low)))
        self.assertLess(_tree_px(shapes), 120)

    def test_note_when_hops_asks_for_a_column_not_there_yet(self):
        """Hops 3 while the spread still goes on but has not reached hop 3: the chart has no Hop 3 column, and the
        title ("so far") does not say why, so a note does. Once nothing can still spread, the title says it."""
        nodes = toy_nodes()
        early = sd.check_order(nodes[nodes["t_reached"] <= 20 * H], 20 * H)  # R has reached X and Y; all open
        self.assertIn("No host at hop 3 yet.", _notes(early, 3, 0, None, None))
        self.assertNotIn("No host at hop", _notes(early, 2, 0, None, None))  # hop 2 is drawn
        late = sd.check_order(nodes, LATER)  # nothing open: the title says ", no further than hop 2"
        self.assertNotIn("No host at hop", _notes(late, 3, 0, None, None))
        leaves = sd.check_order(nodes[nodes["hop"] == 1].query("host != 'R'"), 20 * H)  # no relay
        self.assertNotIn("No host at hop", _notes(leaves, 3, 0, None, None))  # "none has spread further yet"

    def test_hover_says_each_thing_once(self):
        """A host that went no further has "first logon by this account here" as its why: its hover does not say it
        again on the last line, which then gives only the logon count. A relay's hover keeps how it was reached."""
        order = sd.check_order(toy_nodes(), LATER)
        fig = build_figure(*layout(order, "S", collapse_over=None), order, 1, LATER)
        hovers = [h for t in fig.data[4:7] for h in t.hovertext]
        leaf = next(h for h in hovers if h.startswith("<b>L00</b>"))
        self.assertEqual(leaf.lower().count("first logon by this account here"), 1)
        self.assertTrue(leaf.endswith("<br>1 logon on this path"))
        relay = next(h for h in hovers if h.startswith("<b>R</b>"))
        self.assertIn("First logon by this account here; 1 logon on this path", relay)
        line = next(t for t in fig.data if t.mode == "lines" and t.line.shape == "hv")
        self.assertEqual(line.hovertext[1], f"1 host reached by {sd.clock(10 * H)}")

    def test_when_all_at_once(self):
        """The strip's label does not say "half of them by T, the last at T" when both are the same minute."""
        nodes = toy_nodes().iloc[:3].assign(t_reached=10 * H)
        order = sd.check_order(nodes, LATER)
        shapes, members = layout(order, "S")
        label = next(a.text for a in build_figure(shapes, members, order, 1, LATER).layout.annotations
                     if "Running total" in a.text)
        self.assertIn(f"All of them at {sd.clock(10 * H)}.", label)

    def test_one_host_reads_as_one(self):
        """A tree of one host: no "none has spread", no "every host", no "half of them"."""
        nodes = toy_nodes().iloc[:1].assign(is_new=False)  # L00, reached at hour 10 by an account seen there before
        for now, tail in ((20 * H, "the spread has gone no further yet"),
                          (LATER, "the spread went no further from that host")):
            order = sd.check_order(nodes, now)
            self.assertTrue(tree_title("host", "S", order, now, start=1).endswith("had reached 1 host; " + tail))
        self.assertTrue(tree_subtitle(order).startswith("The one host was reached by an account that had logged on "
                                                        "there before."))
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        label = next(a.text for a in fig.layout.annotations if "Running total" in a.text)
        self.assertTrue(label.endswith("<br>The one host was reached at day 1 09:59."))  # second 36000 = 09:59:59

    def test_shapes_are_explained_where_no_block_label_does(self):
        order = sd.check_order(toy_nodes(), LATER)

        def keys(fig):
            return [a.text for a in fig.layout.annotations if a.text.startswith("Shape:")]
        # every leaf in a block: its label explains both shapes, and R, X and Y are circles, which it explains too
        fig = build_figure(*layout(order, "S"), order, 1, LATER)
        self.assertEqual(keys(fig), [])
        self.assertEqual(fig.layout.margin.t, 30)
        # no block: a line above the column headers says what both shapes mean
        fig = build_figure(*layout(order, "S", collapse_over=None), order, 1, LATER)
        self.assertEqual(len(keys(fig)), 1)
        self.assertIn("●</span> first logon there", keys(fig)[0])
        self.assertIn("■</span> logged on there before", keys(fig)[0])
        self.assertEqual(fig.layout.margin.t, 56)  # TOP_PX + KEY_PX
        # in evaluation every host is a circle and only colour speaks
        fig = build_figure(*layout(order, "S", collapse_over=None), order, 1, LATER, EVALUATION, labelled={"X"})
        self.assertEqual(keys(fig), [])

    def test_title_and_subtitle_are_page_text(self):
        """One paragraph each, with no fixed line breaks: the page wraps them to the window's width."""
        order = sd.check_order(toy_nodes(), LATER)
        title, subtitle = tree_title("host", "S", order, LATER, beyond=4), tree_subtitle(order)
        self.assertNotIn("<br>", title + subtitle)
        html = heading(title, subtitle)
        self.assertEqual(html.count("<div"), 2)
        self.assertIn(title, html)
        self.assertIn(subtitle, html)

    def test_spread_goes_on_past_the_hops_drawn(self):
        order = sd.check_order(toy_nodes(), LATER)
        self.assertEqual(tree_title("user", "u9", order, LATER, beyond=4),
                         "By end of day 3, account u9 had reached 18 hosts; the spread went on through 1 of them "
                         "and past hop 2")  # nothing can still spread: no "continues"
        early = sd.check_order(toy_nodes(), 20 * H)  # hosts reached in the last 24 h can still pass it on
        self.assertTrue(tree_title("user", "u9", early, 20 * H, beyond=4).endswith(" and continues past hop 2"))
        self.assertIn("4 more hosts at hop 3 are not drawn: set Hops to 3 to see them.",
                      _notes(order, 2, 4, None, None))
        self.assertIn("1 more host at hop 3 is not drawn: set Hops to 3 to see it.", _notes(order, 2, 1, None, None))
        self.assertIn("1 more host at hop 4 is not drawn.", _notes(order, 3, 1, None, None))


if __name__ == "__main__":
    unittest.main()
