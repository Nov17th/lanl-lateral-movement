"""Check the V5 layout, check order, time handling and figure on a hand-made tree. Run from the repo root:
python -m unittest tests.test_spread_graph"""
import re
import unittest
from unittest import mock

import pandas as pd

from dashboard import spread_data as sd
from dashboard.views.spread_graph import (ACCOUNTS_ORDER, CURVE_PX, EVALUATION, LABEL_DROP_PX, LINE_PX, MARK_STYLE,
                                          NOTE_PX, PRIORITY, ROOT_COLOR, STRIP_LEFT_PX, _count_bars, _flagged,
                                          _mark_column, _marked, _name_widths, _notes, _strip_axis, _table_px, _tree_px,
                                          _y_range, accounts_table, build_figure, check_table, heading, moment,
                                          reached_through, split_figure, tree_subtitle, tree_title)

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
        self.assertAlmostEqual(members["x"].min() + members["x"].max(), 2 * block["hop"])  # centred on its column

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
        self.assertEqual(order.set_index("host")["why"]["L07"], "account had logged on here before")  # no time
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

    def test_hosts_a_relay_reached_follow_it_as_in_the_tree(self):
        nodes = toy_nodes()  # relay R reached X and Y; relay Q, with more behind it, reached Z later than X and Y
        extra = pd.DataFrame([(1, "Q", 9 * H, "S", "u2", True, 1), (2, "Z", 14 * H, "Q", "u3", True, 1),
                              (2, "W", 15 * H, "Q", "u3", True, 1), (2, "V", 16 * H, "Q", "u3", True, 1)],
                             columns=nodes.columns)
        order = sd.check_order(pd.concat([nodes, extra], ignore_index=True))
        self.assertEqual(list(order["host"][:7]), ["Q", "R", "V", "W", "Z", "Y", "X"])  # not by time: Y before W
        shapes, _ = layout(order, "S")
        hop2 = shapes[shapes["hop"] == 2].sort_values("y", ascending=False)["id"]
        self.assertEqual(list(hop2), ["V", "W", "Z", "Y", "X"])  # down the column, as in the list

    def test_relays_with_more_behind_them_first(self):
        nodes = toy_nodes()
        extra = pd.DataFrame([(1, "Q", 9 * H, "S", "u2", True, 1), (2, "Z", 12 * H + 1, "Q", "u3", True, 1)],
                             columns=nodes.columns)
        order = sd.check_order(pd.concat([nodes, extra], ignore_index=True))
        self.assertEqual(list(order["host"][:2]), ["R", "Q"])  # R reached 2 hosts, Q one

    def test_check_table_starts_with_the_alert(self):
        table = check_table(sd.check_order(toy_nodes()), "host", "S", 10 * H)
        self.assertEqual(list(table["Host"][:2]), ["S", "R"])
        self.assertEqual(list(table.columns), ["#", "Group", "Host", "Reached", "◯", "Account", "Why"])
        self.assertEqual(list(table["#"][:2]), [1, 2])
        self.assertEqual(len(table), 19)
        # R and the two hosts it reached are one group, then the first logons, then the rest: the tree's colours
        self.assertEqual(list(table["Group"]), ["◆ Alert"] + ["Check first"] * 3 + ["Then"] * 8 + ["Last"] * 7)
        # the alerted host was not 'reached': its row says where the tree starts instead
        self.assertEqual(table["Why"][0], "the alerted host; the tree starts here, 24 h before the alert")
        self.assertEqual(table["Reached"][0], pd.Timestamp("2000-01-01 09:59:59"))  # the tree's start: day 1 09:59
        self.assertEqual(table["Reached"][1], pd.Timestamp("2000-01-01 10:59:59"))  # a time, so it sorts as one
        # nothing can still spread at this tree's end: the ring's column stays, empty, so no column comes or goes
        self.assertEqual(set(table["◯"]), {""})

    def test_where_from_is_a_column_for_an_account_alert_only(self):
        """From a host alert, hop 1 is reached from the alerted host and Why names where a host further out was
        reached from; from an account alert, hop 1 is reached from many hosts."""
        order = sd.check_order(toy_nodes())
        self.assertIn("reached from R", set(check_table(order, "host", "S", 10 * H)["Why"]))
        table = check_table(order, "user", "u9", 10 * H)
        self.assertEqual(list(table.columns), ["#", "Group", "Host", "Reached", "◯", "From host", "Account", "Why"])
        self.assertEqual(table["Host"][0], order["host"][0])  # no alerted host's row

    def test_text_columns_as_wide_as_their_longest_value(self):
        """Streamlit sizes a column from the rows it shows first: "Check first" below "◆ Alert" was cut."""
        table = check_table(sd.check_order(toy_nodes()), "host", "S", 10 * H)
        widths = {c: config["width"] for c, config in _name_widths(table).items()}
        self.assertEqual(list(widths), ["Group", "Host", "Account"])
        self.assertEqual(widths["Group"], int(7.5 * len("Check first")) + 24)

    def test_red_team_target_stands_next_to_the_host(self):
        table = check_table(sd.check_order(toy_nodes()), "host", "S", 10 * H, labelled={"R", "X"})
        self.assertEqual(list(table.columns[:4]), ["#", "Group", "Host", "Red team target"])
        self.assertEqual(list(table["Red team target"][:4]), ["", "✓", "", "✓"])  # S, R, Y, X: a mark, no checkbox

    def test_hosts_that_can_still_spread_are_marked_in_the_list_and_their_accounts_come_first(self):
        now = 40 * H  # the leaves reached after hour 16 can still pass the spread on
        order = sd.check_order(toy_nodes()[lambda d: d["t_reached"] <= now], now)
        table = check_table(order, "host", "S", 10 * H).set_index("Host")
        self.assertEqual(list(table.columns).index("◯"), list(table.columns).index("Reached") + 1)
        self.assertEqual(sorted(table.index[table["◯"] == "◯"]), [f"L{i:02d}" for i in range(7, 15)])
        accounts = accounts_table(order)
        self.assertEqual(accounts.columns[1], "Last 24 h")
        self.assertEqual(accounts["Account"][0], "u1")  # the leaves' account reached hosts in the last 24 h

    def test_accounts_on_paths_to_check_first_come_first(self):
        table = accounts_table(sd.check_order(toy_nodes())).set_index("Account")
        self.assertEqual(list(table.index), ["u3", "u2", "u1"])  # u3 reached X and Y, u2 reached R
        self.assertEqual(table.loc["u3", "Check first"], 2)
        self.assertEqual(table.loc["u1", "Hosts reached"], 15)
        # the words above the list name its order as the list sorts, the columns left to right
        counts = list(table.columns[:3])
        self.assertEqual(sorted(counts, key=ACCOUNTS_ORDER.index), counts)

    def test_a_marked_account_stays_marked_wherever_the_list_sorts_it(self):
        """The mark is set by name, as the list sorts its rows again when the clock moves."""
        table = accounts_table(sd.check_order(toy_nodes()))
        style = [tuple(part.strip() for part in rule.split(":")) for rule in MARK_STYLE.split(";")]
        for rows in (table, table.iloc[::-1]):
            styles = _marked(rows.style, "Account", "u2")._compute().ctx
            marked = {(rows["Account"].iloc[r], tuple(css)) for (r, _), css in styles.items() if css}
            self.assertEqual(marked, {("u2", tuple(style))})  # every cell of that row, bold on a light ground
        self.assertFalse(any(_marked(table.style, "Account", None)._compute().ctx.values()))  # none chosen: no mark

    def test_one_character_columns_are_centred_where_streamlit_can(self):
        with mock.patch("streamlit.column_config.TextColumn", side_effect=lambda *a, **k: k):
            self.assertEqual(_mark_column("◯", width=40)["alignment"], "center")
        # Streamlit 1.53 has no alignment: the column is made without it
        with mock.patch("streamlit.column_config.TextColumn", side_effect=[TypeError(), {"label": "◯"}]) as column:
            self.assertEqual(_mark_column("◯"), {"label": "◯"})
            self.assertNotIn("alignment", column.call_args.kwargs)

    def test_tables_as_tall_as_the_tree_within_limits(self):
        rows = lambda tree_px, n: (_table_px(tree_px)(pd.DataFrame({"a": range(n)})) - 38) // 35
        self.assertEqual(rows(300, 100), 10)  # a short tree: still 10 rows
        self.assertEqual(rows(52 + 38 + 35 * 15, 100), 15)  # as many as fit beside it
        self.assertEqual(rows(3000, 100), 20)  # a tall tree: 20 at most, so a list below a tree stays short
        self.assertEqual(rows(3000, 4), 4)  # a short list: no empty rows

    def test_account_counts_are_bars_on_their_own_scale(self):
        table = accounts_table(sd.check_order(toy_nodes()))
        self.assertEqual(set(_count_bars(table)), {"Last 24 h", "Check first", "Hosts reached"})
        # no host to check first, none reached in the last 24 h: the columns stay, at 0, so none comes or goes
        nodes = toy_nodes()
        table = accounts_table(sd.check_order(nodes[nodes["hop"] == 1], LATER))
        self.assertEqual(list(table.columns[1:4]), ["Last 24 h", "Check first", "Hosts reached"])
        self.assertEqual((table["Last 24 h"].sum(), table["Check first"].sum()), (0, 0))


class ReachedThroughTests(unittest.TestCase):
    def test_a_host_and_the_hosts_reached_through_it(self):
        order = sd.check_order(toy_nodes(), LATER)
        self.assertEqual(reached_through(order, "S", "R"), {"R", "X", "Y"})
        self.assertEqual(reached_through(order, "S", "X"), {"X"})
        self.assertEqual(reached_through(order, "S", "L03"), {"L03"})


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
        # as of Now, not a forecast: the start host can reach new hosts later, so not "stopped", but since when none was
        self.assertEqual(title, f"S: 18 hosts reached by end of day 3, none since {sd.clock(24 * H)}")
        self.assertIn("Check first</b></span>: the one host that passed it on and the 2 it reached.", subtitle)
        self.assertNotIn("·", subtitle + title)  # sentences, not dots
        self.assertIsNone(fig.layout.title.text)  # page text above the chart instead (heading), so it wraps
        self.assertEqual(fig.layout.margin.t, 56)  # the column headers, and the key line's room, kept when it is empty
        self.assertEqual(len(fig.frames), 0)  # no animation frames: they would show hosts before they were known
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
        hours = len(range(H, LATER, H))  # a point at the end of every hour, for the hover to find on flat parts
        self.assertEqual((list(line.y)[0], list(line.y)[-1], len(line.y)), (0, 18, 20 + hours))
        self.assertEqual((line.x[0], line.x[-1]), (sd.to_day(1), sd.to_day(LATER)))
        self.assertIsNone(line.fill)  # a line: the area under a running count stands for nothing
        self.assertEqual(fig.layout.yaxis2.ticktext, ("0", "18"))  # from 0, up to the hosts reached
        self.assertEqual(len(fig.data[11].x), 3)  # a dot for each host to check first: R, X and Y
        self.assertTrue(all(0 < y <= 18 for y in fig.data[11].y))  # on the line, never below it

    def test_hosts_that_can_still_spread(self):
        now = 40 * H  # hosts reached after hour 16 can still spread: L07 to L14
        order = sd.check_order(toy_nodes(), now)
        shapes, members = layout(order, "S")
        title = tree_title("host", "S", order, now)
        fig = build_figure(shapes, members, order, 1, now)
        self.assertEqual(title, "S: 18 hosts reached by day 2 16:00, still going")
        self.assertNotIn("can still spread", tree_subtitle(order))  # the key line says it, or a block's label
        self.assertEqual(len(fig.data[7].x), 8)  # a ring on each
        self.assertTrue(fig.data[9].text[0].startswith("15 hosts with no spread<br>from them yet, one dot each"))
        self.assertTrue(fig.data[9].text[0].endswith("◯</span> 8 can still spread"))  # how many: the block's label
        key = [a.text for a in fig.layout.annotations if "◯</span> can still spread (last 24 h)" in a.text]
        self.assertEqual(len(key), 1)  # what a ring means, and over what time: the key line

    def test_a_host_picked_is_marked_with_the_path_to_it(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        pos = shapes.set_index("id")
        tree, _ = split_figure(build_figure(shapes, members, order, 1, LATER, PRIORITY, picked="X"))
        path, mark = tree.data[3], tree.data[-1]  # the path under the hosts, the mark over everything
        self.assertEqual((list(path.x), list(path.y)), ([0, 1, 2], [pos.at[h, "y"] for h in ("S", "R", "X")]))
        self.assertEqual(path.line.color, ROOT_COLOR)
        self.assertEqual((mark.name, mark.customdata, mark.marker.line.color), ("picked", ("X",), ROOT_COLOR))
        self.assertEqual(sorted(tree.data[-3].text), ["<b>X</b>", "R", "Y"])  # bold, where the other names go
        dot = build_figure(shapes, members, order, 1, LATER, PRIORITY, picked="L03")
        self.assertEqual(dot.data[3].x[-1], pos.at["block:S", "x_bracket"])  # a dot's path ends at its bracket
        names = dot.data[9]  # a dot has no name, but the one picked does: above it, as dots sit side by side
        self.assertEqual((names.text[-1], names.textposition[-1]), ("<b>L03</b>", "top center"))
        for gone in (None, "Q"):  # nothing picked, or a host the tree does not hold at this clock
            self.assertEqual(len(build_figure(shapes, members, order, 1, LATER, PRIORITY, picked=gone).data), 12)

    def test_the_hosts_an_account_reached_are_marked_with_their_paths(self):
        """u3 reached X and Y through R: both are outlined, named in bold, with a path each, and no name is added
        to a dot (an account can reach hundreds)."""
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        tree, _ = split_figure(build_figure(shapes, members, order, 1, LATER, PRIORITY, marked=("X", "Y")))
        path, marks = tree.data[3], tree.data[-1]
        self.assertEqual(list(path.x), [0, 1, 2, None, 0, 1, 2])  # one path to each, with a gap between
        self.assertEqual((marks.name, sorted(marks.customdata), marks.marker.line.color),
                         ("marked", ["X", "Y"], ROOT_COLOR))
        self.assertEqual(sorted(tree.data[-3].text), ["<b>X</b>", "<b>Y</b>", "R"])
        dots = build_figure(shapes, members, order, 1, LATER, PRIORITY, marked=("L01", "L02"))
        self.assertEqual(len(dots.data[9].text), 3)  # the names of R, X and Y only

    def test_every_host_and_dot_carries_its_name_for_a_click(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER, PRIORITY)
        hosts = [h for trace in fig.data[4:7] for h in trace.customdata]
        self.assertEqual(sorted(hosts), sorted(order["host"]))
        self.assertEqual(fig.data[3].customdata, ("S",))  # the start: a click there lists every host again
        self.assertEqual(sorted(fig.data[11].customdata), ["R", "X", "Y"])  # the dots on the strip

    def test_no_rings_when_every_host_can_still_spread(self):
        now = 30 * H  # every toy host was reached less than 24 h before
        order = sd.check_order(toy_nodes(), now)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, now)
        self.assertEqual(len(fig.data[7].x), 0)  # a mark on every host would single out none
        self.assertNotIn("can still spread", tree_subtitle(order))  # no rings, so no legend for them
        self.assertTrue(tree_title("host", "S", order, now).endswith(", still going"))  # the title says it instead
        self.assertNotIn("◯", fig.data[9].text[0])

    def test_evaluation_mode(self):
        order = sd.check_order(toy_nodes(), LATER)
        subtitle = tree_subtitle(order, {"X", "R", "Q"}, labelled={"X", "R", "L00"}, seed="S")
        # the found count after the set it counts in, so two "x of y" with near numbers do not stand side by side
        self.assertTrue(subtitle.endswith("3 of 18 are red team targets; of the 3 that the red team reached from S, "
                                          "the tree found 2."))
        found_all = tree_subtitle(order, {"X", "R"}, labelled={"X", "R"}, seed="S")
        self.assertIn("the tree found both hosts the red team reached from S.", found_all)
        self.assertIn("the tree found the one host the red team reached from S.",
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
        everyone = set(order["host"]) | {"Q"}
        subtitle = tree_subtitle(order, {"X", "R", "Q"}, labelled={"X"}, seed="S", reached_all=everyone)
        self.assertIn("the tree found all 3 that the red team", subtitle)

    def test_what_an_alert_flags(self):
        t =sd.DAY + 17 * H + 1  # the first second of day 2 17:00, as the alert queue passes it
        self.assertEqual(_flagged(t, "hour"), "the hour from day 2 17:00 to day 2 18:00")
        self.assertEqual(_flagged(t + 54 * 60, "step"), "the step at day 2 17:54")

    def test_short_history_note(self):
        """In the data's first days, a "first logon" is often only the first one in the data: say so."""
        order = sd.check_order(toy_nodes(), LATER)
        self.assertIn("The data begins on day 1", _notes(order, 2, 0, None, None, start=1))
        self.assertIn("before day 4", _notes(order, 2, 0, None, None, start=3 * sd.DAY))
        self.assertNotIn("The data begins", _notes(order, 2, 0, None, None, start=3 * sd.DAY + 1))

    def test_root_hover_names_the_alert_or_the_start(self):
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        self.assertEqual(build_figure(shapes, members, order, 1, LATER).data[3].hovertext, ("The alerted host",))
        self.assertEqual(build_figure(shapes, members, order, 1, LATER, alerted=False).data[3].hovertext,
                         ("The start host",))
        fig = build_figure(shapes, members, order, 1, LATER, seed_type="user")
        self.assertEqual(fig.data[3].hovertext, ("The alerted account",))

    def test_no_further_spread(self):
        order = sd.check_order(toy_nodes().query("hop == 1 and host != 'R'"), LATER)
        self.assertEqual(tree_title("host", "S", order, LATER),
                         f"S: 15 hosts reached by end of day 3, none since {sd.clock(24 * H)}, none passed it on")
        self.assertTrue(tree_subtitle(order).startswith("Start with the "))
        self.assertTrue(tree_subtitle(order).endswith("</span> 8 hosts reached by a first logon there."))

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
        self.assertIn("shaded: the last 24 h, 0 hosts", [a.text for a in late.layout.annotations])  # all closed
        self.assertEqual((bands[0].x0, bands[0].x1), (sd.to_day(LATER - sd.WINDOW), sd.to_day(LATER)))
        order = sd.check_order(nodes[nodes["t_reached"] <= 30 * H], 30 * H)
        shapes, members = layout(order, "S")
        early = build_figure(shapes, members, order, 1, 30 * H)  # the last 24 h would be most of the strip
        self.assertFalse([s for s in early.layout.shapes if s.type == "rect"])
        later = nodes.assign(t_reached=nodes["t_reached"] + 30 * H)  # reached from hour 40: the 14 known by 50 h
        order = sd.check_order(later[later["t_reached"] <= 50 * H], 50 * H)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, 50 * H)
        self.assertIn("shaded: the last 24 h, 14 hosts", [a.text for a in fig.layout.annotations])  # its count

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
        self.assertEqual(fig.layout.yaxis2.ticktext[-1], str(len(order)))
        label = next(a for a in fig.layout.annotations if "Running total" in a.text)
        self.assertGreaterEqual(label.yshift, 12)

    def test_strip_splits_off_with_all_it_had(self):
        """Each trace, note and shape goes to the part it belongs to, and the theme goes to both."""
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        tree, strip = split_figure(fig)
        self.assertEqual({t.xaxis for t in strip.data}, {"x2"})
        self.assertEqual(len(tree.data) + len(strip.data), len(fig.data))
        self.assertNotIn("xaxis2", tree.layout.to_plotly_json())

        def notes(part):
            return [a.text for a in part.layout.annotations]

        self.assertEqual(len(notes(tree)) + len(notes(strip)), len(notes(fig)))
        self.assertTrue(any("Running total" in t for t in notes(strip)))
        self.assertTrue(any(t.startswith("shaded: the last 24 h") for t in notes(strip)))
        self.assertEqual(notes(tree)[:3], ["<b>Start</b>", "<b>Hop 1: 16 hosts</b>", "<b>Hop 2: 2 hosts</b>"])
        self.assertTrue(notes(tree)[3].startswith("Shape:"))  # the column headers, then the key line
        self.assertEqual(len(tree.layout.shapes) + len(strip.layout.shapes), len(fig.layout.shapes))
        self.assertEqual([s.type for s in strip.layout.shapes], ["rect", "line"])  # the last 24 h and the top line
        for part in (tree, strip):
            self.assertEqual(part.layout.font, fig.layout.font)
            self.assertEqual(part.layout.hovermode, fig.layout.hovermode)
        self.assertEqual(tree.layout.yaxis.range, fig.layout.yaxis.range)
        self.assertEqual(strip.layout.xaxis2.range, fig.layout.xaxis2.range)
        self.assertEqual(strip.layout.yaxis2.range, fig.layout.yaxis2.range)

    def test_split_keeps_the_sizes_and_puts_the_strip_label_on_top(self):
        """The tree keeps its rows' height and column headers, the strip its curve's; the strip's label starts at its
        top and at its left edge."""
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        fig = build_figure(shapes, members, order, 1, LATER)
        tree, strip = split_figure(fig)
        area = fig.layout.height - fig.layout.margin.t - fig.layout.margin.b
        self.assertEqual(tree.layout.margin.t, fig.layout.margin.t)
        self.assertEqual(tree.layout.height - tree.layout.margin.t - tree.layout.margin.b,
                         round(area * (1 - fig.layout.yaxis.domain[0])))
        self.assertEqual(strip.layout.height - strip.layout.margin.t - strip.layout.margin.b, CURVE_PX)
        self.assertEqual(strip.layout.margin.b, fig.layout.margin.b)  # the time axis
        label = next(a for a in strip.layout.annotations if "Running total" in a.text)
        lines = label.text.count("<br>") + 1
        self.assertEqual(lines, 2)  # with the line on the dots
        # the label hangs LABEL_DROP_PX below the strip's top, level with the title, in room for its lines
        self.assertEqual((label.yanchor, label.yshift), ("top", strip.layout.margin.t - LABEL_DROP_PX))
        self.assertEqual(strip.layout.margin.t, LABEL_DROP_PX + NOTE_PX + lines * LINE_PX)
        self.assertEqual((strip.layout.margin.l, label.xshift), (STRIP_LEFT_PX, -STRIP_LEFT_PX))  # label at the edge
        nodes = toy_nodes()  # no host to check first yet: no dots, so a label of one line
        early = nodes[nodes["t_reached"] <= 10 * H]
        order = sd.check_order(early, 10 * H)
        shapes, members = layout(order, "S")
        _, strip = split_figure(build_figure(shapes, members, order, 1, 10 * H))
        label = next(a for a in strip.layout.annotations if "Running total" in a.text)
        self.assertEqual(label.text.count("<br>"), 0)
        self.assertEqual(strip.layout.margin.t, LABEL_DROP_PX + NOTE_PX + LINE_PX)

    def test_tree_widens_only_for_a_block_near_its_right_edge(self):
        """A block is centred on its column with its label beside it, so a block before the last column leaves the
        tree its usual width, and a block in the last column needs a wider one."""
        order = sd.check_order(toy_nodes(), LATER)  # 15 leaves of S in a block at hop 1
        self.assertEqual(build_figure(*layout(order, "S"), order, 1, LATER).layout.xaxis.range, (-sd.X_PAD, 2.7))
        rows = [(1, "R", 10 * H, "S", "u1", True)] + [(2, f"L{i:02d}", 11 * H + i * H, "R", "u2", i % 2 == 0)
                                                      for i in range(15)]  # 15 leaves of R in a block at hop 2
        nodes = pd.DataFrame(rows, columns=["hop", "host", "t_reached", "src_comp", "src_user", "is_new"])
        order = sd.check_order(nodes.assign(n_logon=1), LATER)
        self.assertGreater(build_figure(*layout(order, "S"), order, 1, LATER).layout.xaxis.range[1], 2.7)

    def test_tree_stays_put_as_the_clock_moves(self):
        """Rings, the key line on them and a block's line counting them come and go as the clock moves; the tree's
        ranges and its top are set for them all along, so the tree does not move when they do."""
        figs = []
        for now in (40 * H, LATER):  # 8 hosts can still spread, then none
            order = sd.check_order(toy_nodes(), now)
            figs.append(build_figure(*layout(order, "S"), order, 1, now))
        self.assertIn("can still spread", figs[0].data[9].text[0])
        self.assertNotIn("can still spread", figs[1].data[9].text[0])
        for get in (lambda f: f.layout.xaxis.range, lambda f: f.layout.yaxis.range, lambda f: f.layout.margin.t):
            self.assertEqual(*map(get, figs))

    def test_color_by_moves_nothing(self):
        """Switching Color by recolours the tree: the same x and y range, height, room for the key line and for the
        strip's label, though the evaluation's block label is shorter and the strip there has no dots."""
        order = sd.check_order(toy_nodes(), LATER)
        shapes, members = layout(order, "S")
        check = build_figure(shapes, members, order, 1, LATER)
        evaluation = build_figure(shapes, members, order, 1, LATER, EVALUATION, labelled={"X", "R"})
        block = next(t for t in evaluation.data if t.mode == "text" and t.text).text[0]
        self.assertEqual(block.count("<br>"), 2)  # one line fewer than in the check order: all 15 are not labelled
        for part in (lambda f: f.layout.xaxis.range, lambda f: f.layout.yaxis.range, lambda f: f.layout.height,
                     lambda f: f.layout.margin.t, lambda f: f.layout.yaxis.domain):
            self.assertEqual(part(check), part(evaluation))
        for one, other in zip(split_figure(check), split_figure(evaluation)):
            self.assertEqual((one.layout.height, one.layout.margin.t), (other.layout.height, other.layout.margin.t))

    def test_rows_are_the_same_height_in_a_small_tree(self):
        """A tree of two hosts has its rows ROW_PX apart, as a big tree does."""
        order = sd.check_order(toy_nodes().iloc[:2], LATER)
        shapes, members = layout(order, "S")
        low, high = _y_range(shapes)
        self.assertEqual(_tree_px(shapes), round(sd.ROW_PX * (high - low)))
        self.assertLess(_tree_px(shapes), 120)

    def test_note_when_hops_asks_for_a_column_not_there_yet(self):
        """Hops 3 while the spread still goes on but has not reached hop 3: the chart has no Hop 3 column, and the
        title ("still going") does not say why, so a note does. Once nothing can still spread, no note."""
        nodes = toy_nodes()
        early = sd.check_order(nodes[nodes["t_reached"] <= 20 * H], 20 * H)  # R has reached X and Y; all open
        self.assertIn("No host at hop 3 yet.", _notes(early, 3, 0, None, None))
        self.assertNotIn("No host at hop", _notes(early, 2, 0, None, None))  # hop 2 is drawn
        late = sd.check_order(nodes, LATER)  # nothing open: no "still going" in the title
        self.assertNotIn("No host at hop", _notes(late, 3, 0, None, None))
        leaves = sd.check_order(nodes[nodes["hop"] == 1].query("host != 'R'"), 20 * H)  # no relay
        self.assertNotIn("No host at hop", _notes(leaves, 3, 0, None, None))  # "none passed it on yet"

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
        self.assertIn(f"1 host reached by {sd.clock(10 * H)}", line.hovertext)

    def test_hover_finds_the_count_on_flat_parts_and_on_the_dots(self):
        """Every hour of the strip has a point, so a hover on a long flat part still says how many hosts were reached
        by then; a host to check first says how many had been reached when it was."""
        order = sd.check_order(toy_nodes(), LATER)
        fig = build_figure(*layout(order, "S"), order, 1, LATER)
        line, dots = fig.data[10], fig.data[11]
        times = sorted(order["t_reached"])
        for hour in (1, 30, 71):
            i = list(line.x).index(sd.to_day(hour * H))
            reached = sum(t <= hour * H for t in times)
            self.assertEqual(line.y[i], reached)
            self.assertTrue(line.hovertext[i].endswith(f"reached by {moment(hour * H)}"))
        for x, text in zip(dots.x, dots.hovertext):
            reached = sum(sd.to_day(t) <= x for t in times)
            self.assertTrue(text.endswith(f"<br>{reached} hosts reached by then"))

    def test_one_host_reads_as_one(self):
        """A tree of one host: "not passed on", not "none passed it on"; "the one host", not "every host"."""
        nodes = toy_nodes().iloc[:1].assign(is_new=False)  # L00, reached at hour 10 by an account seen there before
        for now, tail in ((20 * H, ", not passed on yet"), (LATER, f", none since {sd.clock(10 * H)}, not passed on")):
            order = sd.check_order(nodes, now)
            self.assertEqual(tree_title("host", "S", order, now), f"S: 1 host reached by {moment(now)}{tail}")
        self.assertTrue(tree_subtitle(order).startswith("The one host was reached by an account that had logged on "
                                                        "there before."))

    def test_key_line_says_what_shapes_and_rings_mean(self):
        order = sd.check_order(toy_nodes(), LATER)

        def keys(fig):
            return [a.text for a in fig.layout.annotations if a.text.startswith("Shape:")]
        # hosts drawn on their own (R, X and Y, with the leaves in a block or not): a line above the column headers
        # says what both shapes mean, though a block's label says it for its own dots
        for drawn in (layout(order, "S"), layout(order, "S", collapse_over=None)):
            fig = build_figure(*drawn, order, 1, LATER)
            self.assertEqual(len(keys(fig)), 1)
            self.assertIn("●</span> first logon there", keys(fig)[0])
            self.assertIn("■</span> logged on there before", keys(fig)[0])
        # in evaluation every host is a circle and only colour speaks
        fig = build_figure(*layout(order, "S", collapse_over=None), order, 1, LATER, EVALUATION, labelled={"X"})
        self.assertEqual(keys(fig), [])
        # rings, on hosts drawn on their own or on a block's dots: the line says what a ring means, in either mode
        now = 40 * H  # L07 to L14 can still spread
        early = sd.check_order(toy_nodes(), now)
        for drawn in (layout(early, "S", collapse_over=None), layout(early, "S")):
            for mode, labelled in ((PRIORITY, None), (EVALUATION, {"X"})):
                fig = build_figure(*drawn, early, 1, now, mode, labelled)
                ring = [a.text for a in fig.layout.annotations if "◯</span> can still spread (last 24 h)" in a.text]
                self.assertEqual(len(ring), 1)
        # most hosts can still spread: no rings, and the line says so, so their absence is not read as none
        burst = sd.check_order(toy_nodes(), 30 * H)  # every host was reached in the last 24 h
        fig = build_figure(*layout(burst, "S"), burst, 1, 30 * H)
        self.assertEqual(len(fig.data[7].x), 0)
        note = "◯</span> not drawn: most can still spread"
        self.assertEqual(len([a for a in fig.layout.annotations if note in a.text]), 1)

    def test_notes_name_the_clock_when_the_view_keeps_the_alert(self):
        order = sd.check_order(toy_nodes(), LATER)
        self.assertTrue(_notes(order, 2, 0, None, None, clock_now=5 * sd.DAY).startswith(
            "This view keeps the moment the alert was raised; the dashboard's clock is at end of day 5."))
        self.assertNotIn("keeps the moment", _notes(order, 2, 0, None, None))

    def test_title_and_subtitle_are_page_text(self):
        """One paragraph each, with no fixed line breaks: the page wraps them to the window's width."""
        order = sd.check_order(toy_nodes(), LATER)
        title, subtitle = tree_title("host", "S", order, LATER, beyond=4), tree_subtitle(order)
        self.assertNotIn("<br>", title + subtitle)
        html = heading(title, subtitle)
        self.assertEqual(html.count("<div"), 4)  # the title and the subtitle, each in a grid for the room it keeps
        self.assertIn(title, html)
        self.assertIn(subtitle, html)
        unseen = "<div style='grid-area:1/1;visibility:hidden' aria-hidden='true'>{}</div>"
        other = tree_subtitle(order, {"X"}, labelled={"X"}, seed="S")  # evaluation's, laid unseen in the same cell
        self.assertIn(unseen.format(other), heading(title, subtitle, [other]))
        going = tree_title("host", "S", order, LATER, beyond=4, still=True)  # the form while hosts can still spread
        self.assertTrue(going.endswith("and still going"))
        self.assertIn(unseen.format(going), heading(title, subtitle, forms=[going]))

    def test_spread_goes_on_past_the_hops_drawn(self):
        order = sd.check_order(toy_nodes(), LATER)
        self.assertEqual(tree_title("user", "u9", order, LATER, beyond=4),
                         f"Account u9: 18 hosts reached by end of day 3, none since {sd.clock(24 * H)}, past hop 2")
        # a host past the hops drawn counts too: reached later, it can still pass it on, or it is the last reached
        self.assertTrue(tree_title("user", "u9", order, LATER, beyond=4, last=60 * H).endswith("and still going"))
        quiet = tree_title("user", "u9", order, LATER, beyond=4, last=40 * H)
        self.assertIn(f", none since {sd.clock(40 * H)},", quiet)
        # nothing can still spread above: no "still going"
        early = sd.check_order(toy_nodes(), 20 * H)  # hosts reached in the last 24 h can still pass it on
        self.assertTrue(tree_title("user", "u9", early, 20 * H, beyond=4).endswith(", past hop 2 and still going"))
        self.assertIn("4 more hosts at hop 3 are not drawn: set Hops to 3 to see them.",
                      _notes(order, 2, 4, None, None))
        self.assertIn("1 more host at hop 3 is not drawn: set Hops to 3 to see it.", _notes(order, 2, 1, None, None))
        self.assertIn("1 more host at hop 4 is not drawn.", _notes(order, 3, 1, None, None))


if __name__ == "__main__":
    unittest.main()
