"""V5, the spread graph: from one alerted host or account, which hosts had been reached by now, through which ones the
spread went on, when, and so which hosts and accounts to check first. Everything comes from the logons known at the
dashboard's clock (dashboard.clock): the tree, a timeline strip, the check list and the accounts used. An evaluation
mode compares the tree with the red team labels known by then."""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis.spread import red_team_seeds
from dashboard import clock
from dashboard import soc_replay as sr
from dashboard import soc_state as soc
from dashboard import spread_data as sd
from dashboard.clock import moment
from dashboard.follow_row import follow_row
from dashboard.live_chart import live_chart
from dashboard.style import AMBER, style_figure

PRIORITY, EVALUATION = "Check order", "Red team label (evaluation)"
LIVE, AT_ALERT = "Live", "When the alert was raised"
HOPS = (2, 3)  # one hop is not offered: telling which hosts the spread went on from needs the next hop
# One colour per group, in check order: steps in lightness (L* 47, 64, 81), and a hue only for the group to check
# first. Shape says how a host was reached (circle: a first logon there; square: logged on there before), except in
# evaluation, where every host is a circle.
GROUPS = {
    PRIORITY: [("Check first: on a path that went further", AMBER),
               ("Then: no spread from it, first logon there", "#929cab"),
               ("Last: no spread from it, logged on there before", "#c3cad4")],
    EVALUATION: [("Red team targets", "#b91c1c"), ("Not labelled", "#a3acb9")],
}
GROUP_WORDS = [name.split(":")[0] for name, _ in GROUPS[PRIORITY]]  # Check first, Then, Last: the check list's Group
ALERT_WORD = "◆ Alert"  # the alerted host's Group, with the diamond the tree draws it as
START_WORD = "◆ Start"  # the same for a start host with no alert
TIME_FORMAT = "[day] DDD HH:mm"  # moment.js, for _when's moments: DDD is the day of the year
# The accounts' counts, short enough for five columns in the lists' width; their help says them in full. The order
# names them in quotes, so "Check first" reads as a column and not as advice.
ACCOUNTS_ORDER = 'Largest first, by "Last 24 h", then "Check first", then "Hosts reached".'
COUNT_HELP = {"Last 24 h": "Hosts this account reached in the last 24 h: they can still pass the spread on, so the "
                           "account was used in the spread lately.",
              "Check first": "Hosts to check first that this account reached.",
              "Hosts reached": "Hosts this account reached, in the tree or in the branch the list is narrowed to."}
ROOT_COLOR, BRACKET_COLOR, EDGE_COLOR, PATH_COLOR = "#172033", "#94a3b8", "#dfe4ea", "#a3adbb"
MAX_TEXT = 60  # above this many hosts drawn one by one, names show on hover only
SIZE, DOT, ROOT_PX = 10, 6, 16  # a host drawn on its own, a host as a dot in a block, the start's diamond
# An isolated host is drawn as a lock in place of its mark, about 1.4 times the mark's size, as the lock's body fills
# about 80% of its box: the start's, a host's and a dot's keep the order of their marks' sizes, and a dot's is about
# as wide as the dots' pitch (sd.DOT_PX), so it covers no other dot
ROOT_LOCK_PX, LOCK_PX, DOT_LOCK_PX = 22, 14, 9
CUT_BAR_Y = 0.04  # the bar of a cut-off of the start on the strip: this far up from its time axis, as a share of it
CUT_CHAR_PX, CUT_LINE_PX = 7, 16  # a character of a cut-off's name on the strip (11 px text), at most, and its line
LABEL_LINE_PX, LABEL_CHAR_PX = 16, 6.0  # a line of a block's label (12 px text) and a character of it, at most
# A white halo, so a name stays readable where an edge passes under it (above a relay, its incoming edge does);
# a few stacked shadows, as one soft shadow leaves the edge showing through the letters.
HALO = "0 0 1px white, 0 0 2px white, 0 0 2px white, 0 0 3px white, 0 0 4px white"
# The SOC's cut-offs: on the strip, in the start's ink, the strongest, as intensity pops out without a new hue (the
# tree's colours are the check order, light grey is the strip's last 24 h and a list's marked row, blue is the
# dashboard's own for what is selected); a lock, in the tree in place of the host's mark and in the lists and the
# line over the tree before the name, a mark that pops out without filling a cell or framing a node (a dark frame is
# the outline of the host picked).
CUT_COLOR, LOCK = ROOT_COLOR, sd.LOCK
ISOLATED, RESET = "Isolated until", "Reset until"  # the lists' columns of the cut-offs
OPEN_COLOR = "#111827"  # the ring around a host that can still pass the spread on (reached less than 24 h before Now)
TOP_PX, BOTTOM_PX = 30, 34  # the column headers above; the strip's time axis below, its labels and no more
KEY_PX = 26  # a line above the column headers for what shapes and rings mean: kept when empty, so nothing moves
SHAPE_COLOR = "#64748b"  # the shape key's symbols: grey, as the key is about shape, which every colour shares
NOTE_PX = 12  # between the strip's top line and the text above it, so the text reads as its label, not its data
LINE_PX = 16  # a line of the strip's label
GAP_PX = NOTE_PX + LINE_PX  # above the strip, for its label: one line, a second when it has dots
CURVE_COLOR, CURVE_PX = "#64748b", 120  # the strip's line and its height
TREE_MIN_PX, LISTS_PX = 608, 560  # the tree's column at its narrowest (sd.PLOT_PX plus margins); the lists' column
TREE_GROW, LISTS_GROW = 1, 1  # their shares of the spare width
TABS_PX, MIN_ROWS, MAX_ROWS = 52, 10, 20  # the tabs above a table; the rows a table shows, before it scrolls
NAME_CHAR_PX = 7.5  # a character of a host or account name in a table cell, at most
START_PX = 480  # the "Start from" box: the longest example's name fits
BAND_GAP_REM = 1  # added between the settings and the title, on top of Streamlit's own gap (1rem)
BAND_COLOR = "#eef1f5"  # the last 24 h on the strip, when a host reached can still pass the spread on
# A host or account marked in a list: bold, on a light grey ground.
MARK_STYLE = "background-color: #e2e8f0; font-weight: 700"
# The toolbar keeps only "download as PNG", for an incident report; zoom and pan would only lose the view.
CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["zoom", "pan", "select", "lasso2d", "zoomIn", "zoomOut",
                                                            "autoScale", "resetScale"]}


def _group(tier):
    """The check order group of each tier, as GROUPS[PRIORITY] numbers them: 0 check first (tiers 1 and 2), 1 then
    (tier 3), 2 last (tier 4)."""
    return np.select([tier <= 2, tier == 3], [0, 1], 2)


def _host_hover(r, labelled):
    n = int(r.n_logon)
    how = "First logon by this account here" if r.is_new else "Account had logged on here before"
    count = f"{n} logon{'s' if n != 1 else ''} on this path"
    still = f"; can still spread until {sd.clock(r.t_reached + sd.WINDOW)}" if r.open else ""
    lines = [f"<b>{r.host}</b>: {r.why}{still}", f"Hop {r.hop}, reached {sd.clock(r.t_reached)}",
             f"From {r.src_comp} as {r.src_user}",
             # the first line already says how, for a host that went no further (its why is that phrase)
             count[0].upper() + count[1:] if r.why.lower().startswith(how.lower()) else f"{how}; {count}"]
    if labelled is not None:
        lines.append("Red team target" if r.host in labelled else "Not labelled")
    return "<br>".join(lines)


def _y_range(shapes, labels=()):
    """Every point is at y >= 0 (see sd.layout); the top is the highest host or block row, plus room for a name. The
    bottom leaves room for every line of each block's label (y, text), which reads down from the block's top: a small
    block can have a label taller than itself."""
    top = shapes["top"].max() if "top" in shapes else shapes["y"].max()
    low = min([-0.6] + [y - (text.count("<br>") + 1) * LABEL_LINE_PX / sd.ROW_PX - 0.3 for y, text in labels])
    return [low, max(shapes["y"].max(), top) + 1]


def _tree_px(shapes, labels=()):
    """Exactly ROW_PX per row: fewer would make names and a block's dots overlap, more would draw a small tree looser
    than a big one."""
    low, high = _y_range(shapes, labels)
    return round(sd.ROW_PX * (high - low))


def _points(shapes, members, order, mode, labelled):
    """Every host the tree draws, on its own or as a dot in a block, with its group (colour) and shape."""
    hosts = shapes[shapes["kind"] == "host"]
    pts = pd.concat([
        pd.DataFrame({"host": hosts["id"].to_numpy(), "x": hosts["hop"].to_numpy(dtype=float),
                      "y": hosts["y"].to_numpy(), "dot": False, "block": None}),
        members.assign(dot=True)[["host", "x", "y", "dot", "block"]],
    ], ignore_index=True)
    cols = ["host", "hop", "t_reached", "src_comp", "src_user", "is_new", "n_logon", "tier", "why", "open"]
    pts = pts.merge(order[cols], on="host")
    pts["is_new"] = pts["is_new"].fillna(False).astype(bool)
    pts["labelled"] = pts["host"].isin(labelled) if labelled is not None else False
    if mode == PRIORITY:
        pts["group"] = _group(pts["tier"])
        pts["circle"] = pts["is_new"]
    else:
        pts["group"] = np.where(pts["labelled"], 0, 1)
        pts["circle"] = True
    pts["hover"] = [_host_hover(r, labelled) for r in pts.itertuples()]
    return pts.sort_values(["group", "circle"], ascending=[True, False], kind="stable").reset_index(drop=True)


def _edges(shapes, order):
    """Line coordinates: light edges, edges on a path the spread went on along (to a relay, or past hop 1), and the
    brackets that join each block of dots to its parent's edge."""
    pos = {r.id: (r.hop, r.y) for r in shapes.itertuples()}
    tier = dict(zip(order["host"], order["tier"]))
    lines = {False: ([], []), True: ([], [])}
    bx, by = [], []
    for row in shapes[shapes["kind"] != "root"].itertuples():
        px, py = pos[row.parent]
        path = row.hop >= 2 or tier.get(row.id) == 1
        if row.kind == "block":  # one edge to a bracket that spans the block: the parent reached all of them
            x, tick = row.x_bracket, 0.8 * row.pitch
            lines[path][0].extend([px, x, None])
            lines[path][1].extend([py, row.y, None])
            bx += [x + tick, x, x, x + tick, None]
            by += [row.top, row.top, row.bottom, row.bottom, None]
        else:
            lines[path][0].extend([px, row.hop, None])
            lines[path][1].extend([py, row.y, None])
    return lines[False], lines[True], (bx, by)


def _path_to(shapes, members, host):
    """(x, y) of the edges from the start to `host`, through each host it was reached from; for a host in a block, to
    the block's bracket."""
    pos = shapes.set_index("id")
    node = host if host in pos.index else members.loc[members["host"] == host, "block"].iloc[0]
    xs = [pos.at[node, "hop"] if node == host else pos.at[node, "x_bracket"]]
    ys = [pos.at[node, "y"]]
    while pos.at[node, "kind"] != "root":
        node = pos.at[node, "parent"]
        xs.append(pos.at[node, "hop"])
        ys.append(pos.at[node, "y"])
    return xs[::-1], ys[::-1]


def _key(color, circle):
    """A coloured symbol for text: the colour and shape of the dots it names, so the label is the legend."""
    return f"<span style='color:{color}'>{'●' if circle else '■'}</span>"


RING_KEY = f"<span style='color:{OPEN_COLOR}'>◯</span>"


def _rings_drawn(pts):
    """A ring marks the hosts that can still spread only while they are at most half of them: a mark most hosts have
    singles out none (right after an alert nearly every host can still spread). Then "still going" in the title and
    the strip's shade over the last 24 h say it."""
    return 0 < int(pts["open"].sum()) <= len(pts) / 2


def _block_labels(shapes, pts, mode, rings=None):
    """Per block, a label beside it: how many dots, then one line per kind of dot (group and shape) in its own colour
    and shape, and how many can still spread (what a ring means is on the key line), so the label is the legend.
    rings: whether to count the rings; by default, when they are drawn."""
    rings = _rings_drawn(pts) if rings is None else rings
    xs, ys, text = [], [], []
    for b in shapes[shapes["kind"] == "block"].itertuples():
        m = pts[pts["block"] == b.id]
        n_open = int(m["open"].sum())
        label = (f"{_n(len(m), 'host')} with no spread<br>from them yet, one dot each" if n_open else
                 f"{_n(len(m), 'host')} that went<br>no further, one dot each")
        for g, square in sorted(set(zip(m["group"], ~m["circle"]))):  # group first, circles before squares
            count = int(((m["group"] == g) & (m["circle"] != square)).sum())
            words = (("red team target" + ("" if count == 1 else "s")) if g == 0 else "not labelled") \
                if mode == EVALUATION else ("logged on there before" if square else "by a first logon there")
            label += f"<br>{_key(GROUPS[mode][g][1], not square)} {count} {words}"
        if n_open and rings:
            label += f"<br>{RING_KEY} {n_open} can still spread"
        xs.append(b.x_end + b.pitch)  # two dots' pitch past the block's last column
        ys.append(b.top)
        text.append(label)
    return xs, ys, text


def _key_line(pts, mode, locked=False):
    """A line above the tree for what marks mean, over the hosts it is first read on: circle and square, when hosts
    are drawn on their own (a block's label, often a screen further down, is the legend of its own dots only; not in
    evaluation, where every host is a circle and only colour speaks), and the ring, whenever rings are drawn (a
    block's label counts its own), or that rings are left off because most hosts can still spread; and the lock,
    when a host of the tree is isolated now. Empty otherwise."""
    parts, shapes = [], set(pts["circle"])
    if mode == PRIORITY and not pts["dot"].all():
        words = {True: "first logon there", False: "logged on there before"}
        parts.append("Shape: " + "&nbsp;&nbsp;&nbsp;".join(f"{_key(SHAPE_COLOR, c)} {words[c]}" for c in (True, False)
                                                           if c in shapes))
    if _rings_drawn(pts):
        parts.append(f"{RING_KEY} can still spread (last 24 h)")
    elif pts["open"].any():  # no ring does not mean none can spread: the list marks them all
        parts.append(f"{RING_KEY} not drawn: most can still spread")
    if locked:
        parts.append(f"{LOCK} isolated now")
    return ("&nbsp;" * 6).join(parts)


def _span(shapes, ltext, hops):
    """How many hops wide the tree's x range must be so each block's label fits beside its block on the narrowest
    plot (sd.PLOT_PX): left of the block its column, then the block's right half (it is centred on the column), then
    the label. A block in the last columns, or a wide label, needs more room than the usual hops + 2 * X_PAD."""
    usual = span = hops + 2 * sd.X_PAD
    for b, text in zip(shapes[shapes["kind"] == "block"].itertuples(), ltext):
        width = LABEL_CHAR_PX * max(len(re.sub(r"<[^>]+>", "", line)) for line in text.split("<br>"))
        right = (b.x_end - b.hop) * sd.PLOT_PX / usual  # the block past its column, in pixels (not widened yet)
        room = sd.PLOT_PX - right - 16 - width  # pixels left of the block's column
        span = max(span, (b.hop + sd.X_PAD) * sd.PLOT_PX / room)
    return span


def _stretch(shapes, members, factor):
    """Widen every block about its column by factor, so its dots stay DOT_PX apart on a wider x range."""
    shapes, members = shapes.copy(), members.copy()
    block = shapes["kind"] == "block"
    hop = shapes.loc[block, "hop"]
    for col in ("x_bracket", "x_end"):
        shapes.loc[block, col] = hop + (shapes.loc[block, col] - hop) * factor
    shapes.loc[block, "pitch"] *= factor
    column = members["block"].map(dict(zip(shapes.loc[block, "id"], hop)))
    members["x"] = column + (members["x"] - column) * factor
    return shapes, members


def _strip_axis(start, now):
    """Ticks for the time strip, chosen by how long it spans. Every label sits under its own tick, which marks a
    moment: from 3 days on, the start of a day ("day 5" where day 5 begins), with a short light tick where each other
    day begins; under 3 days, 00:00, 06:00 and so on."""
    first_day, last_day = sd.to_day(start), sd.to_day(now + 1)
    if last_day - first_day >= 3:
        # the days that begin on the strip; not the one that begins where it ends (the end of day 29 is not day 30)
        days = range(int(np.ceil(first_day)), int(np.ceil(last_day)))
        every = next((k for k in (1, 2, 5, 10) if len(days) / k <= 10), 20)  # 10 labels fit a 520 px strip
        shown = [d for d in days if d % every == 0]  # day 5, 10, 15 ... rather than counted from the first day
        return {"tickvals": shown, "ticktext": [f"day {d}" for d in shown], "ticks": "outside", "ticklen": 6,
                "tickcolor": "#94a3b8",
                "minor": {"tick0": 1, "dtick": 1, "ticks": "outside", "ticklen": 3, "tickcolor": "#e2e8f0"}}
    span_h = (now + 1 - start) / 3600
    step = next((h for h in (1, 2, 3, 6, 12) if span_h / h <= 8), 24)
    hours = np.arange(np.ceil((start - 1) / 3600 / step) * step, (now + 1) / 3600 + 1e-9, step)
    vals = hours * 3600 + 1
    text = [f"day {int(h) // 24 + 1}" if int(h) % 24 == 0 else sd.clock(v).split(" ")[-1] for h, v in zip(hours, vals)]
    return {"tickvals": [sd.to_day(v) for v in vals], "ticktext": text, "ticks": "outside", "ticklen": 4,
            "tickcolor": "#cbd5e1"}


def _n(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def _one(count, word):
    """'one host' for a single one, as in 'the one host that passed it on'; '3 hosts' otherwise."""
    return f"one {word}" if count == 1 else _n(count, word)


def tree_title(seed_type, seed, order, now, beyond=0, last=None, still=None):
    """What the chart is, then its one point: who, how many hosts it had reached by when, and how far the spread goes
    on. Counts the chart shows itself (per hop, in the last 24 h, the hosts to check first) are left to it. Facts as
    of `now`, not a forecast: nothing says the spread "stopped", as the start can still reach new hosts at hop 1.
    "Still going" while a host reached can still pass it on; otherwise "none since" the last host was reached.
    beyond: hosts one hop past the hops drawn; last: when the last host was reached, past the hops drawn too (by
    default the last one drawn); still: the form to write, for the room it takes (by default the one that holds)."""
    last = int(order["t_reached"].max() if last is None else last)
    who = seed if seed_type == "host" else f"Account {seed}"
    head = f"{who}: {_n(len(order), 'host')} reached by {moment(now)}"
    relays, hops = int((order["tier"] == 1).sum()), int(order["hop"].max())
    still = last > int(now) - sd.WINDOW if still is None else still
    if still:
        if not relays and not beyond:
            return head + (", not passed on yet" if len(order) == 1 else ", none passed it on yet")
        return head + (f", past hop {hops} and still going" if beyond else ", still going")
    head += f", none since {sd.clock(last)}"  # next to the count it goes with
    if not relays and not beyond:
        return head + (", not passed on" if len(order) == 1 else ", none passed it on")
    return head + (f", past hop {hops}" if beyond else "")


def tree_subtitle(order, seed_targets=None, labelled=None, seed="", reached_all=None):
    """What to do with the tree, with the colour it refers to written into the words (no separate legend): which
    hosts to check first, or in evaluation how many reached hosts are red team targets and how many of the red team's
    targets from this start the tree found, both as known at Now.
    reached_all: every host the tree reached, past the hops drawn too (a target found at a further hop is found)."""
    if seed_targets is not None:
        reached = set(order["host"])
        key = _key(GROUPS[EVALUATION][0][1], True)
        hit = len(reached & (labelled or set()))
        n_found, aim = len(seed_targets & (reached_all or reached)), len(seed_targets)
        found = (f"; the red team had reached none from {seed} by then" if not aim else
                 f"; the tree found the one host the red team reached from {seed}" if n_found == aim == 1 else
                 f"; the tree found both hosts the red team reached from {seed}" if n_found == aim == 2 else
                 f"; the tree found all {aim} that the red team reached from {seed}" if n_found == aim else
                 f"; of the {aim} that the red team reached from {seed}, the tree found {n_found}")
        if len(reached) == 1:
            head = f"{key} The one host is {'a' if hit else 'not a'} red team target"
        else:
            head = f"{key} {hit} of {len(reached)} {'is a red team target' if hit == 1 else 'are red team targets'}"
        return head + found + "."
    tiers = order["tier"].value_counts()
    if tiers.get(1, 0):
        key = f"<span style='color:{GROUPS[PRIORITY][0][1]}'><b>● Check first</b></span>"
        they = "they" if tiers.get(1, 0) > 1 else "it"
        reached = int(tiers.get(2, 0))
        return (f"{key}: the {_one(int(tiers.get(1, 0)), 'host')} that passed it on and the "
                f"{'one host' if reached == 1 else reached} {they} reached.")
    key = _key(GROUPS[PRIORITY][1][1], True)
    first = int(tiers.get(3, 0))
    lead = (f"Start with the {key} {_one(first, 'host')} reached by a first logon there" if first else
            "The one host was reached by an account that had logged on there before" if len(order) == 1 else
            "Every host was reached by an account that had logged on there before")
    return lead + "."


def _cut_name_place(times, t0, start, now, name, others=()):
    """(side, at_bottom): where the name of a cut-off that began at t0 goes beside its line on the strip. The first of
    four places, towards the strip's middle then away from it, at the bottom (above the bar) then at the top, that
    keeps inside the strip and that neither the count's line nor another cut-off's line (others, their times) crosses;
    else the one crossed least. Measured on the strip at its narrowest, where the name takes the most time. times:
    when each host was reached, sorted."""
    span = (len(name) * CUT_CHAR_PX + 4) / STRIP_PLOT_PX * (now - start)  # the seconds the name covers
    at, total, tall = max(t0, start), max(len(times), 1), CUT_LINE_PX / CURVE_PX
    sides = ("left", "right") if at - start > (now - start) / 2 else ("right", "left")
    best = (np.inf, sides[0], True)
    for side in sides:
        a, b = (at - span, at) if side == "left" else (at, at + span)
        if a < start or b > now:
            continue
        # the count only rises, so across [a, b] its line passes every height from its count at a to that at b
        low, high = np.searchsorted(times, [a, b], side="right") / total
        for at_bottom in (True, False):
            y0, y1 = (2 * CUT_BAR_Y, 2 * CUT_BAR_Y + tall) if at_bottom else (1 - tall, 1)
            crossed = min(high, y1) - max(low, y0) + any(a < x < b for x in others)
            if crossed < 0:
                return side, at_bottom
            best = min(best, (crossed, side, at_bottom))
    return best[1:]


def build_figure(shapes, members, order, start, now, mode=PRIORITY, labelled=None, seed_type="host", picked=None,
                 marked=(), isolated=None, cuts=(), alerted=True):
    """The tree known at `now` and the time strip: how many hosts had been reached at each moment from the tree's start
    to `now`, one step per host, and a dot on the step of each host to check first. Built as one figure, as they
    share the hosts, and shown apart (split_figure). `picked`, a host chosen in the tree or the check list, is marked:
    a dark outline, its name in bold where names go and the path to it from the start drawn dark. `marked`, the hosts
    an account chosen in its list reached, are marked the same way, without adding names to dots. `isolated`, the
    hosts the SOC has isolated at `now` ({host: when it is back}), are drawn as a lock in place of their mark, the
    start too, so it is in the same place for every host; the lists give their group meanwhile. `cuts`, the start's
    own cut-offs up to `now` ((from, to): the host isolated or the account reset), are
    marked on the strip. Every host and dot carries its name in customdata, for a click to send."""
    hops = int(shapes["hop"].max())
    usual = hops + 2 * sd.X_PAD
    # Switching Color by recolours the tree and moves nothing, and nor does the clock: a change in place is seen, a
    # jump is missed. So the room for the blocks' labels and for the strip's label is what either mode needs (the
    # check order's words are the longer, and are known without the red team's labels), and the labels are measured
    # at their longest, as if every host could still spread: the longer words for a block and a line on its rings.
    modes = [(PRIORITY, None)] + ([(mode, labelled)] if mode != PRIORITY else [])
    longest = [_block_labels(shapes, _points(shapes, members, order, m, lab).assign(open=True), m, rings=True)
               for m, lab in modes]
    span = max(_span(shapes, text, hops) for _, _, text in longest)
    if span > usual:  # room for a block's label: a wider x range, and blocks widened to keep their dots apart
        shapes, members = _stretch(shapes, members, span / usual)
    pts = _points(shapes, members, order, mode, labelled)
    isolated = isolated or {}
    back = pts["host"].map(isolated)
    if back.notna().any():
        pts.loc[back.notna(), "hover"] += "<br>Isolated by the SOC until " + back.dropna().astype(int).map(moment)
    ref = pts if mode == PRIORITY else _points(shapes, members, order, PRIORITY, None)  # what check order would draw
    # The strip counts hosts reached up to each moment: a step of one at the second each host was reached, flat up to
    # `now`. Nothing is binned, so the line drawn so far keeps its shape as the clock moves on. A point at the end of
    # every hour on the flat parts too: a hover finds the point nearest the pointer, and a long flat part has none.
    times = np.sort(pts["t_reached"].to_numpy())
    total = len(times)
    first_hour = -(-int(start) // clock.HOUR) * clock.HOUR  # the end of the first hour at or after the start
    hours = np.arange(first_hour, int(now), clock.HOUR)
    by_hour = np.searchsorted(times, hours, side="right")
    xs = np.concatenate([[start], times, hours, [now]])
    at = np.argsort(xs, kind="stable")
    curve_x = sd.to_day(xs[at])
    curve_y = np.concatenate([[0], np.arange(1, total + 1), by_hour, [total]])[at]
    curve_hover = np.array(["start of the tree"]
                           + [f"{_n(k, 'host')} reached by {sd.clock(t)}" for k, t in enumerate(times, 1)]
                           + [f"{_n(k, 'host')} reached by {moment(h)}" for k, h in zip(by_hour, hours)]
                           + [f"{_n(total, 'host')} reached by {moment(now)}"], dtype=object)[at]
    step = np.empty(total, dtype=int)  # each host's step on the line: its rank by the time it was reached
    step[np.argsort(pts["t_reached"].to_numpy(), kind="stable")] = np.arange(1, total + 1)
    first = (pts["group"].to_numpy() == 0) & (mode == PRIORITY)
    gap_px = GAP_PX + (LINE_PX if (ref["group"] == 0).any() else 0)  # the line on the dots, or room for it
    named = pts[~pts["dot"]] if int((~pts["dot"]).sum()) <= MAX_TEXT else pts.iloc[:0]
    if picked not in set(named["host"]):  # a dot, or a tree too big for names: the host picked is still named
        named = pd.concat([named, pts[pts["host"] == picked]])
    # names above relays sit in the gap the layout leaves for them, and above a dot, as dots sit side by side; other
    # names to the right of their host
    named = named.assign(position=np.where(named["host"].isin(shapes["parent"]) | named["dot"], "top center",
                                           "middle right"))
    light, path, (bx, by) = _edges(shapes, order)
    root = shapes[shapes["kind"] == "root"]
    rings = pts[pts["open"]] if _rings_drawn(pts) else pts.iloc[:0]
    mark = next(pts[pts["host"] == picked].itertuples(), None)
    marks = pts[pts["host"].isin(marked) & (pts["host"] != picked)]

    traces = [
        go.Scatter(x=light[0], y=light[1], mode="lines", line={"color": EDGE_COLOR, "width": 1}, hoverinfo="skip"),
        go.Scatter(x=path[0], y=path[1], mode="lines", line={"color": PATH_COLOR, "width": 1.2}, hoverinfo="skip"),
        go.Scatter(x=bx, y=by, mode="lines", line={"color": BRACKET_COLOR, "width": 1.5}, hoverinfo="skip"),
    ]
    if mark is not None or len(marks):  # under the hosts, so they stay whole where the paths meet them
        px, py = [], []
        for host in ([mark.host] if mark is not None else []) + list(marks["host"]):
            x, y = _path_to(shapes, members, host)
            px += ([None] if px else []) + x  # a gap between paths
            py += ([None] if py else []) + y
        traces.append(go.Scatter(x=px, y=py, mode="lines", line={"color": ROOT_COLOR, "width": 2}, hoverinfo="skip"))
    seed_word = f"The {'alerted' if alerted else 'start'} {'host' if seed_type == 'host' else 'account'}"
    traces += [
        go.Scatter(x=root["hop"], y=root["y"], mode="markers+text", textposition="middle left",
                   text=list(root["id"]), hoverinfo="text",
                   marker={"symbol": "diamond", "color": ROOT_COLOR,  # sized as its lock, so the name clears it
                           "size": [ROOT_LOCK_PX if h in isolated else ROOT_PX for h in root["id"]],
                           "opacity": [0 if h in isolated else 1 for h in root["id"]]},
                   hovertext=[seed_word], customdata=list(root["id"])),
    ]
    for g, (name, color) in enumerate(GROUPS[mode]):
        part = pts[pts["group"] == g]
        traces.append(go.Scatter(
            x=part["x"], y=part["y"], mode="markers", name=name, hoverinfo="text", hovertext=part["hover"],
            customdata=part["host"],
            marker={"size": [DOT if d else SIZE for d in part["dot"]], "color": color,
                    "opacity": [0 if h in isolated else 1 for h in part["host"]],
                    "symbol": ["circle" if c else "square" for c in part["circle"]],
                    "line": {"color": "white", "width": [0.5 if d else 1 for d in part["dot"]]}}))
    traces.append(go.Scatter(x=rings["x"], y=rings["y"], mode="markers", hoverinfo="skip",
                             marker={"symbol": "circle-open", "color": OPEN_COLOR,
                                     "size": np.where(rings["dot"], DOT + 4, SIZE + 6),
                                     "line": {"width": np.where(rings["dot"], 1, 2)}}))
    name_px = np.where(named["host"].isin(isolated) & ~named["dot"], LOCK_PX, SIZE)  # a name clears a lock
    traces.append(go.Scatter(x=named["x"], y=named["y"], textposition=named["position"],
                             text=[f"<b>{h}</b>" if h == picked or h in marked else h for h in named["host"]],
                             mode="markers+text", hoverinfo="skip", marker={"size": name_px, "opacity": 0},
                             textfont={"size": 12, "shadow": HALO}))
    lx, ly, ltext = _block_labels(shapes, pts, mode)
    traces.append(go.Scatter(x=lx, y=ly, text=ltext, mode="text", textposition="bottom right",
                             textfont={"size": 12, "color": "#475569"}, hoverinfo="skip"))
    # A line, not a filled area: the area under a running count stands for no quantity.
    traces.append(go.Scatter(xaxis="x2", yaxis="y2", x=curve_x, y=curve_y, mode="lines", line_shape="hv",
                             line={"color": CURVE_COLOR, "width": 1.5}, hoverinfo="text", hovertext=curve_hover))
    # Each host to check first is a dot on its own step of the line. Dots of a burst overlap, so they are partly
    # transparent (overlaps read darker) and the count is given in words.
    dotted = pts[first]
    reached_by = np.searchsorted(times, dotted["t_reached"].to_numpy(), side="right")  # ties included
    traces.append(go.Scatter(xaxis="x2", yaxis="y2", mode="markers", x=sd.to_day(dotted["t_reached"].to_numpy()),
                             y=step[first], cliponaxis=False,
                             marker={"size": 7, "color": GROUPS[mode][0][1], "opacity": 0.7, "line": {"width": 0},
                                     "symbol": ["circle" if c else "square" for c in dotted["circle"]]},
                             hoverinfo="text", customdata=dotted["host"],
                             hovertext=[f"{h}<br>{_n(k, 'host')} reached by then" for h, k in
                                        zip(dotted["hover"], reached_by)]))
    if len(marks):
        traces.append(go.Scatter(
            name="marked", x=marks["x"], y=marks["y"], mode="markers", hoverinfo="text", hovertext=marks["hover"],
            customdata=marks["host"],
            marker={"size": np.where(marks["dot"], DOT, SIZE) + 4,
                    "color": [GROUPS[mode][int(g)][1] for g in marks["group"]],
                    "symbol": np.where(marks["circle"], "circle", "square"),
                    "line": {"color": ROOT_COLOR, "width": 2}}))
    if mark is not None:  # last, so nothing covers it; named, so the chart can find it to make it pulse
        traces.append(go.Scatter(
            name="picked", x=[mark.x], y=[mark.y], mode="markers", hoverinfo="text", hovertext=[mark.hover],
            customdata=[mark.host],
            marker={"size": (DOT if mark.dot else SIZE) + 4, "color": GROUPS[mode][int(mark.group)][1],
                    "symbol": "circle" if mark.circle else "square", "line": {"color": ROOT_COLOR, "width": 2}}))
    locked, start_locked = pts[back.notna()], root[root["id"].isin(isolated)]
    if len(locked) or len(start_locked):  # last, so nothing covers a lock; a host picked keeps its outline around it
        traces.append(go.Scatter(name="locked", x=[*locked["x"], *start_locked["hop"]],
                                 y=[*locked["y"], *start_locked["y"]], mode="text",
                                 text=[LOCK] * (len(locked) + len(start_locked)), textposition="middle center",
                                 textfont={"size": [*np.where(locked["dot"], DOT_LOCK_PX, LOCK_PX),
                                                    *[ROOT_LOCK_PX] * len(start_locked)]}, hoverinfo="skip"))
    fig = go.Figure(data=traces)

    labels = [(y, text) for _, ys, texts in longest for y, text in zip(ys, texts)]
    tree_px = _tree_px(shapes, labels)
    area = tree_px + gap_px + CURVE_PX
    key_line = _key_line(pts, mode, bool(set(isolated) & ({*pts["host"], *root["id"]})))
    top = TOP_PX + KEY_PX
    height = top + area + BOTTOM_PX
    per_hop = order.groupby("hop").size()
    for k in range(hops + 1):  # column headers written on the chart instead of axis ticks
        text = "Start" if k == 0 else f"Hop {k}: {_n(int(per_hop.get(k, 0)), 'host')}"
        fig.add_annotation(x=k, y=1, yref="paper", text=f"<b>{text}</b>", showarrow=False, yanchor="bottom",
                           yshift=4, font={"size": 13, "color": "#475569"})
    if key_line:  # a line of its own above the column headers, left aligned with the chart
        fig.add_annotation(x=0, xref="paper", xanchor="left", xshift=-20, y=1, yref="paper", yanchor="bottom",
                           yshift=4 + KEY_PX, text=key_line, showarrow=False, align="left", borderpad=0,
                           font={"size": 12, "color": "#475569"})
    n_first = int(first.sum())
    key = ("" if not n_first else f"<br><span style='color:{GROUPS[mode][0][1]}'>●</span> marks the step of "
           + ("the one host" if n_first == 1 else "each host") + " to check first.")  # how many: the subtitle
    fig.add_annotation(x=0, y=1, xref="x2 domain", yref="y2 domain", xanchor="left", yanchor="bottom", yshift=NOTE_PX,
                       showarrow=False, align="left", font={"size": 12, "color": "#475569"},
                       text=f"<b>Running total of hosts reached</b> since {sd.clock(start)}.{key}")
    # The last 24 h (the hosts that can still spread), shaded only once that is at most half the strip. Its label sits
    # above the strip, as the shade can be narrower than the label, and says how many hosts it holds.
    if int(now) - int(start) >= 2 * sd.WINDOW:
        fig.add_shape(type="rect", xref="x2", yref="y2 domain", x0=sd.to_day(now - sd.WINDOW), x1=sd.to_day(now),
                      y0=0, y1=1, fillcolor=BAND_COLOR, line={"width": 0},
                      layer="below")
        fig.add_annotation(x=sd.to_day(now), y=1, xref="x2", yref="y2 domain", xanchor="right", yanchor="bottom",
                           yshift=NOTE_PX, showarrow=False, font={"size": 12, "color": "#64748b"},
                           text=f"shaded: the last 24 h, {_n(int(pts['open'].sum()), 'host')}")
    # The start's own cut-offs: a line where each began and a bar as long as it held, so the count before and after it
    # reads at a glance; no shade, as the strip's shade is the last 24 h. Named once, beside the first line, where
    # neither the count's line nor another cut-off's crosses the name (_cut_name_place), and with the names' halo,
    # so it stays readable where every place is crossed. A bar shrinks as the strip spans more days, to a sliver for
    # an hour's reset over weeks: the lines are traces, so a hover on any of them says when it began and ended.
    name = f"{root['id'].iloc[0]} {'isolated' if seed_type == 'host' else 'reset'}"
    lines = [(t0, t1) for t0, t1 in cuts if t0 >= start]
    for i, (t0, t1) in enumerate(cuts):
        x0 = sd.to_day(max(t0, start))
        fig.add_shape(type="line", xref="x2", yref="y2 domain", x0=x0, x1=sd.to_day(min(t1, now)), y0=CUT_BAR_Y,
                      y1=CUT_BAR_Y, line={"color": CUT_COLOR, "width": 5})
        if i == 0:
            side, at_bottom = _cut_name_place(times, t0, start, now, name, [s for s, _ in lines if s != t0])
            fig.add_annotation(x=x0, y=2 * CUT_BAR_Y if at_bottom else 1, xref="x2", yref="y2 domain",
                               showarrow=False, yanchor="bottom" if at_bottom else "top",
                               xanchor="right" if side == "left" else "left", xshift=-4 if side == "left" else 4,
                               font={"size": 11, "color": CUT_COLOR, "shadow": HALO}, text=name)
    if lines:  # points all along each line, as a hover finds the point nearest the pointer; None between lines
        heights = [*np.linspace(0, max(total, 1), 9), None]
        fig.add_trace(go.Scatter(
            name="cut", xaxis="x2", yaxis="y2", mode="lines", line={"color": CUT_COLOR, "width": 1.5},
            hoverinfo="text", x=[sd.to_day(t0) for t0, _ in lines for _ in heights], y=heights * len(lines),
            hovertext=[f"{name} {moment(t0)} to {moment(t1)}" for t0, t1 in lines for _ in heights]))
    # A line at the top count, like the zero line at the bottom, so the strip has a visible top and the count marks it.
    fig.add_shape(type="line", xref="x2 domain", yref="y2 domain", x0=0, x1=1, y0=1, y1=1,
                  line={"color": "#cbd5e1", "width": 1})
    style_figure(fig)
    fig.update_layout(  # the title and subtitle are page text above the chart (see heading), so they wrap to its width
        height=height, showlegend=False,
        xaxis={"range": [-sd.X_PAD, span - sd.X_PAD], "visible": False, "fixedrange": True},
        yaxis={"range": _y_range(shapes, labels), "visible": False,
               "domain": [(gap_px + CURVE_PX) / area, 1],
               "fixedrange": True},
        xaxis2={"anchor": "y2", "range": [sd.to_day(start), sd.to_day(now)],
                "tickfont": {"size": 12, "color": "#64748b"}, "showgrid": False, "zeroline": False,
                "showline": False, "fixedrange": True,
                # no automargin: an end tick label fits the margin, and a wider margin would move the strip
                "automargin": False, "tickmode": "array", **_strip_axis(start, now)},
        yaxis2={"anchor": "x2", "domain": [0, CURVE_PX / area], "range": [0, max(total, 1)],
                # numbers only: "hosts" is in the strip's label, so the scale takes little of the strip's width
                "tickvals": [0, max(total, 1)], "ticktext": ["0", str(total)],
                "tickfont": {"size": 12, "color": "#64748b"}, "showgrid": False,
                "zeroline": True, "zerolinecolor": "#cbd5e1", "zerolinewidth": 1, "fixedrange": True},
        margin={"l": 20, "r": 20, "t": top, "b": BOTTOM_PX},
    )
    return fig


STRIP_LEFT_PX = 47  # the strip's left margin, for its scale: 5 digits, as LANL has under 18,000 computers
STRIP_PLOT_PX = LISTS_PX - STRIP_LEFT_PX - 20  # the strip's plot at its narrowest: the lists' column less its margins
LABEL_DROP_PX = 5  # the strip's label this much below the strip's top: its first line level with the tree's title
LISTS_GAP_PX = 21  # between the strip and the tabs: their labels as far apart as the settings and the title (32 px)
STATUS_PX = 24 + 8  # the line above the check list that says which hosts it holds, and the gap below it
STICKY_TOP_REM = 4.5  # where the lists' column stays as the page scrolls: under Streamlit's header (3.75rem)


def split_figure(fig):
    """(tree, strip): the figure built as one, split in two so the strip can head the lists' column, where it stays on
    the first screen however tall the tree grows. Every layout setting goes to both, the theme's included. The strip's
    label starts at its top, level with the heading over the tree, and at its left edge, like the tabs under it."""
    lay = fig.layout.to_plotly_json()
    area = lay["height"] - lay["margin"]["t"] - lay["margin"]["b"]
    tree_px = round(area * (1 - lay["yaxis"]["domain"][0]))
    curve_px = round(area * lay["yaxis2"]["domain"][1])
    label_px = round(area * lay["yaxis"]["domain"][0]) - curve_px

    def on_strip(item):
        return "x2" in str(item.get("xref")) or "y2" in str(item.get("yref"))

    notes, marks = lay.get("annotations", []), lay.get("shapes", [])
    common = {k: v for k, v in lay.items() if k not in
              ("xaxis", "yaxis", "xaxis2", "yaxis2", "annotations", "shapes", "height", "margin")}
    tree = go.Figure([t for t in fig.data if t.xaxis != "x2"], {
        **common, "xaxis": lay["xaxis"], "yaxis": {**lay["yaxis"], "domain": [0, 1]},
        "annotations": [a for a in notes if not on_strip(a)], "shapes": [m for m in marks if not on_strip(m)],
        "height": lay["margin"]["t"] + tree_px + 8, "margin": {**lay["margin"], "b": 8}})
    strip_notes = [a for a in notes if on_strip(a)]
    for a in strip_notes:
        if a["text"].startswith("<b>Running total"):
            # the label hangs from the strip's top, at its left edge: with one line where room is kept for two, the
            # space goes below it
            a.update(xshift=-STRIP_LEFT_PX, yanchor="top", yshift=label_px)
    strip = go.Figure([t for t in fig.data if t.xaxis == "x2"], {
        **common, "xaxis": {"visible": False}, "yaxis": {"visible": False},
        "xaxis2": {**lay["xaxis2"], "domain": [0, 1]}, "yaxis2": {**lay["yaxis2"], "domain": [0, 1]},
        "annotations": strip_notes, "shapes": [m for m in marks if on_strip(m)],
        "height": LABEL_DROP_PX + label_px + curve_px + lay["margin"]["b"],
        "margin": {**lay["margin"], "l": STRIP_LEFT_PX, "t": LABEL_DROP_PX + label_px}})
    return tree, strip


@st.cache_resource
def _store(root):
    return sd.connect(root)


def _con(root):
    """A connection of its own to the shared database, for this run's queries. A DuckDB connection runs one call at
    a time and refuses a second (another session, or a rerun while the last run's query still goes); its cursor is
    a separate connection to the same database, views included."""
    return _store(root).cursor()


@st.cache_resource(show_spinner="Fetching the logons…", max_entries=32)  # shared, never changed: no copy per run
def _events(root, seed_type, seed, start):
    return sd.events(_con(root), seed_type, seed, start)


def _soc_key(root):
    """The session's SOC replay (docs/soc-loop.md) as a cache key, soc_replay.session_key(); None before its inputs
    exist."""
    return None if sr.missing_inputs(root) else sr.session_key(st.session_state)


def _soc_run(root, soc_key):
    return None if soc_key is None else sr.run_for(root, soc_key)


def _cut_offs(run, now):
    """({host: when it is back}, {account: when it is back}) for the SOC's cut-offs in force at `now`; empty without
    the replay."""
    if run is None:
        return {}, {}
    return soc.in_force_until(run, now, soc.ISOLATE_HOST), soc.in_force_until(run, now, soc.RESET_ACCOUNT)


def _start_cuts(run, seed_type, seed, start, now):
    """The SOC's cut-offs of the start itself up to `now` that held after the tree's start, oldest first, as (from,
    to): the host isolated, or the account reset."""
    if run is None:
        return ()
    kind = soc.ISOLATE_HOST if seed_type == "host" else soc.RESET_ACCOUNT
    a = soc.actions_as_of(run, now)
    a = a[(a["kind"] == kind) & (a["target"] == seed) & (a["end_at"] > start)].sort_values("start_at")
    return tuple(zip(a["start_at"].astype(int), a["end_at"].astype(int)))


@st.cache_resource(show_spinner=False, max_entries=8)  # shared, never changed, as _events
def _events_in_run(root, seed_type, seed, start, soc_key):
    """_events less the logons the session's SOC replay blocked. That does not depend on the clock, so it is worked
    out once per replay, not at each step."""
    return sd.without_blocked(_events(root, seed_type, seed, start), _soc_run(root, soc_key))


@st.cache_data(show_spinner=False, max_entries=64)
def _drawn(root, seed_type, seed, start, hops, now, soc_key=None):
    """The hosts up to `hops` known at `now`, how many lie further out, every host reached, when the last was and
    whether any can still pass the spread on, those further out too, from the logons the SOC's cut-offs did not
    block. Cached: the chart and the lists below it use the same tree, and each step of the clock would otherwise
    build it twice."""
    run = _soc_run(root, soc_key)
    nodes = sd.tree_at(_events_in_run(root, seed_type, seed, start, soc_key), seed_type, seed, start, now)
    drawn = nodes[nodes["hop"] <= hops].reset_index(drop=True)
    last = int(nodes["t_reached"].max()) if len(nodes) else None
    still = bool(sd.can_spread(nodes, now, _cut_offs(run, now)[0]).any())
    return drawn, int((nodes["hop"] > hops).sum()), frozenset(nodes["host"]), last, still


@st.cache_data(show_spinner=False, max_entries=8)
def _red_team_steps(root, soc_key=None):
    """The red team's steps in the world of the session's SOC replay (sd.red_team_steps), read once for it: each step
    of the clock only cuts them."""
    return sd.red_team_steps(_con(root), _soc_run(root, soc_key))


def _targets(root, seed_type, seed, start, now, soc_key=None):
    """The red team's targets as known at `now` (sd.red_team_targets), in the world of the session's SOC replay."""
    return sd.red_team_targets(_red_team_steps(root, soc_key), seed_type, seed, start, now)


@st.cache_data(show_spinner=False, max_entries=64)
def _figure(root, seed_type, seed, start, hops, mode, now, picked=None, marked=(), soc_key=None, alerted=True):
    """(figure, title, its forms, subtitle, other subtitles) for the tree known at `now`: the heading keeps room for the
    title as it reads while hosts can still spread and once none can, and for the other Color by modes' subtitles, so
    the tree stays put."""
    nodes, beyond, reached_all, last, still = _drawn(root, seed_type, seed, start, hops, now, soc_key)
    run = _soc_run(root, soc_key)
    isolated = _cut_offs(run, now)[0]
    order = sd.check_order(nodes, now, isolated)
    subtitles = {PRIORITY: tree_subtitle(order)}
    labelled = None
    if sd.has_labels(_con(root)):
        labelled, seed_targets = _targets(root, seed_type, seed, start, now, soc_key)
        subtitles[EVALUATION] = tree_subtitle(order, seed_targets, labelled, seed, reached_all)
    shapes, members = sd.layout(order, seed)
    return (build_figure(shapes, members, order, start, now, mode, labelled if mode == EVALUATION else None,
                         seed_type, picked, marked, isolated, _start_cuts(run, seed_type, seed, start, now), alerted),
            tree_title(seed_type, seed, order, now, beyond, last, still),
            [tree_title(seed_type, seed, order, now, beyond, last, form) for form in (True, False)],
            subtitles[mode], [other for m, other in subtitles.items() if m != mode])


def heading(title, subtitle, also=(), forms=()):
    """The chart's title and subtitle as page text, so the browser wraps them to the page's width (Plotly does not).
    Laid unseen in the same place, so the tree below does not move: the title's other forms (forms), as "still going"
    and "none reached since" take turns with the clock, and the other Color by modes' subtitles (also)."""
    def stack(shown, unseen):
        return f"<div style='grid-area:1/1'>{shown}</div>" + "".join(
            f"<div style='grid-area:1/1;visibility:hidden' aria-hidden='true'>{s}</div>" for s in unseen)
    # text-wrap: pretty keeps a wrapped line from leaving one word alone on its last line
    return (f"<div style='display:grid;font-size:1.1rem;font-weight:700;color:#172033;line-height:1.4;"
            f"text-wrap:pretty'>{stack(title, forms)}</div>"
            f"<div style='display:grid;font-size:0.9rem;color:#475569;line-height:1.5;margin-top:0.15rem;"
            f"text-wrap:pretty'>{stack(subtitle, also)}</div>")


def _when(seconds):
    """LANL relative seconds as a moment a table sorts by time: day 1 is 1 January 2000, so a day of that year is a
    LANL day, which TIME_FORMAT writes as sd.clock does (day 4 15:46)."""
    return pd.Timestamp("2000-01-01") + pd.to_timedelta(int(seconds) - 1, unit="s")


def check_table(order, seed_type, seed, start, labelled=None, isolated=None, alerted=True):
    """The check list: the start host first (for a host alert), then every host in check order, with its group in the
    tree's words, so the hosts of one group read as equal and the list shows where a group ends. Where each host was
    reached from is a column for an account alert only: from a host alert, hop 1 is reached from the alerted host (the
    first row), and further out the tree's edges show it and Why names it for the hosts reached, so the column would
    only repeat them and leave Why too narrow to read. isolated: {host: when it is back} for the hosts the SOC has
    isolated, once the SOC replay runs; their column then stays, so it does not come and go with the clock. alerted:
    False for a tree with no alert, which starts when the data does."""
    rows = order.assign(reached=order["t_reached"].map(_when), group=[GROUP_WORDS[g] for g in _group(order["tier"])],
                        live=np.where(order["open"], "◯", ""))
    # what to act on first, the reason last; the ring's column, for the hosts that can still spread, is there even when
    # empty, so no column comes or goes as the clock moves
    columns = ["group", "host", "reached", "live", "src_comp", "src_user", "why"]
    if seed_type == "host":
        columns.remove("src_comp")
        # in the tree from its start, which is when it shows: a cell left empty would read "None"
        why = (f"the alerted host; the tree starts here, {sd.LOOK_BACK_H} h before the alert" if alerted
               else "the tree starts here, when the data begins")
        first = pd.DataFrame([{"group": ALERT_WORD if alerted else START_WORD, "host": seed, "reached": _when(start),
                               "live": "", "src_user": "", "why": why}])
        rows = pd.concat([first, rows], ignore_index=True)
    rows = rows[columns]
    table = rows.rename(columns={"group": "Group", "host": "Host", "why": "Why", "reached": "Reached", "live": "◯",
                                 "src_comp": "From host", "src_user": "Account"})
    table.insert(0, "#", range(1, len(table) + 1))
    if isolated is not None:
        table.insert(table.columns.get_loc("Host") + 1, ISOLATED,
                     [f"{LOCK} {moment(isolated[h])}" if h in isolated else "" for h in table["Host"]])
        if "From host" in table:  # an account's tree: the hosts its logons came from, isolated now too
            table["From host"] = [f"{LOCK} {h}" if h in isolated else h for h in table["From host"]]
    if labelled is not None:  # a mark, not a checkbox: nothing here can be ticked
        table.insert(table.columns.get_loc("Host") + 1, "Red team target",
                     np.where(table["Host"].isin(labelled), "✓", ""))
    return table


def reached_through(order, seed, host):
    """`host` and every host reached through it in the tree as drawn (hop 1 is reached from the start)."""
    parent = np.where(order["hop"] == 1, seed, order["src_comp"])
    children = order["host"].groupby(parent).agg(list).to_dict()
    found, todo = set(), [host]
    while todo:
        found.add(todo[-1])
        todo += children.get(todo.pop(), [])
    return found


def accounts_table(order, reset=None):
    """The accounts whose logons built the tree, for deciding which credentials to reset: those that reached hosts in
    the last 24 h first, as they were used in the spread lately, then those on the paths to check first, then by how
    many hosts they reached. Each count's column stays even when all its counts are 0, so no column comes or goes as
    the clock moves. reset: {account: when it is back} for the accounts the SOC has reset, as check_table's
    isolated."""
    g = order.assign(first=order["tier"] <= 2).groupby("src_user")
    table = pd.DataFrame({"Last 24 h": g["open"].sum().astype(int), "Check first": g["first"].sum().astype(int),
                          "Hosts reached": g.size(), "First used": g["t_reached"].min().map(_when),
                          "Last used": g["t_reached"].max().map(_when)})
    table = table.rename_axis("Account").reset_index()
    table = table.sort_values(["Last 24 h", "Check first", "Hosts reached", "First used"],
                              ascending=[False, False, False, True]).reset_index(drop=True)
    if reset is not None:  # last, so the counts keep their places
        table[RESET] = [f"{LOCK} {moment(reset[a])}" if a in reset else "" for a in table["Account"]]
    return table


def _check_first_in_amber(table):
    """'Check first' in the colour the tree gives those hosts, so the list and the tree mark the same hosts."""
    color = GROUPS[PRIORITY][0][1]
    return table.style.map(lambda v: f"color: {color}" if v == GROUP_WORDS[0] else "", subset=["Group"])


def _marked(styler, column, value):
    """The row whose `column` holds `value` in bold on a light ground. Set by name, so the mark stays on that host or
    account wherever the list sorts it as the clock moves; Streamlit's own chosen cell keeps a row number instead."""
    if value is None:
        return styler
    return styler.apply(lambda row: [MARK_STYLE if row[column] == value else "" for _ in row], axis=1)


def _count_bars(table):
    """The accounts' counts as bars from 0 to the largest in each column, with the number beside them, so the accounts
    behind most hosts stand out. Grey of the strip's running total, which also counts hosts reached; not a group's
    grey, as those colours mean the check order."""
    return {c: st.column_config.ProgressColumn(c, format="%d", min_value=0, max_value=max(int(table[c].max()), 1),
                                               color=CURVE_COLOR, width=100, help=COUNT_HELP[c])
            for c in COUNT_HELP}


def _table_columns(table):
    """Column settings shared by both lists: names as wide as their longest value, times written as elsewhere on the
    page and sorted as times, and what the ring column and the red team mark mean."""
    config = {**_name_widths(table),
              **{c: st.column_config.DatetimeColumn(c, format=TIME_FORMAT) for c in ("Reached", "First used",
                                                                                     "Last used") if c in table}}
    if "◯" in table:
        config["◯"] = _mark_column("◯", width=40, help="Reached less than 24 h ago: it can still pass the spread "
                                                       "on, until 24 h after Reached.")
    if "Red team target" in table:
        config["Red team target"] = _mark_column(help="The red team had logged on to this host by then (evaluation).")
    return config


def _mark_column(label=None, **kwargs):
    """A column of one-character marks, centred as a table's single characters are. Streamlit 1.53 has no alignment
    for a column (later versions do): there the column stays aligned left."""
    try:
        return st.column_config.TextColumn(label, alignment="center", **kwargs)
    except TypeError:
        return st.column_config.TextColumn(label, **kwargs)


def _name_widths(table):
    """Group, host and account columns, and those of until when the SOC cut one off, as wide as their longest value or
    their name: Streamlit sizes a column from the rows it shows first, so a longer value further down ("Check first"
    below "◆ Alert") would be cut, and a column still empty would be too narrow for the time once a cut-off fills
    it."""
    return {c: st.column_config.TextColumn(width=int(NAME_CHAR_PX * max([len(c), *table[c].astype(str).str.len()]))
                                           + 24)
            for c in ("Group", "Host", "From host", "Account", ISOLATED, RESET) if c in table}


def _table_px(tree_px):
    """A table's height beside a tree tree_px high: as many rows as fit beside it (the tabs take TABS_PX), at least
    MIN_ROWS and at most MAX_ROWS, so a list that wraps below the tree on a narrow screen stays short; fewer rows
    when the table has fewer. A longer table scrolls."""
    fit = int((tree_px - TABS_PX - 38) // 35)
    return lambda table: min(len(table), max(MIN_ROWS, min(fit, MAX_ROWS))) * 35 + 38


def _soc_status(run, now, hosts, accounts, start, without):
    """The SOC's line over the tree, at the clock: who decides, then sd.soc_words. Two lines high even when it needs
    one, so the tree below does not move as cut-offs come and go."""
    who = "you, on duty" if run.mode == soc.MANUAL else "the automatic team"
    said, after = sd.soc_words(run, now, hosts, accounts, start, without)
    return f"<div style='min-height:2.8rem'><b>SOC ({who}):</b> {said}.{' ' + after if after else ''}</div>"


def _notes(order, hops, beyond, labelled, seed_targets, start=None, reached_all=None, clock_now=None):
    """The notes under the tree. clock_now: the dashboard's clock, when the view keeps the alert's moment instead."""
    notes = ["Reached means a logon arrived from this tree, not that the host is proven compromised."]
    if clock_now is not None:
        notes.insert(0, f"This view keeps the moment the alert was raised; the dashboard's clock is at "
                        f"{moment(clock_now)}. Choose {LIVE} to follow it.")
    if start is not None and start <= sd.WARM_UP_DAYS * sd.DAY:
        notes.append(f"The data begins on day 1, so before day {sd.WARM_UP_DAYS + 1} an account's \"first logon\" to a "
                     "host may just be its first in the data, not its first ever: it weighs less here, and hop 2 may "
                     "take in more hosts.")
    deepest = int(order["hop"].max())
    if deepest < hops and (order["tier"] == 1).any() and order["open"].any():
        # Hops asks for a column the chart cannot draw yet. The title explains it in the other cases: "none passed
        # it on yet", or no "still going" once no host reached can pass it on.
        notes.append(f"No host at hop {deepest + 1} yet.")
    if beyond:
        more = _n(beyond, "more host")
        verb, them = ("is", "it") if beyond == 1 else ("are", "them")
        notes.append(f"{more} at hop {hops + 1} {verb} not drawn" + (f": set Hops to {hops + 1} to see {them}."
                                                                    if hops < max(HOPS) else "."))
    if labelled is not None:
        notes.append("Red team labels only record logons from the red team's own start hosts, so hosts two or more "
                     "hops out are rarely labelled, and a host that is not labelled is not proven clean.")
        missed = sorted(seed_targets - (reached_all or set(order["host"])))
        if missed:
            notes.append(f"Not reached: {', '.join(missed[:12])}{', …' if len(missed) > 12 else ''}.")
    return " ".join(notes)


def _period():
    """The detector's scoring period in words (see sd.ALERT_EVERY)."""
    return {3600: "hour", sd.DAY: "day"}.get(sd.ALERT_EVERY, f"{sd.ALERT_EVERY // 3600} h")


def _flagged(t_alert, flagged):
    """What the alert points at, in words: one step (a red team example), or an hour (an alert from the queue, which
    passes the hour's first second, or one set by hand)."""
    if flagged == "hour":
        return f"the hour from {sd.clock(t_alert)} to {sd.clock(t_alert + 3600)}"
    return f"the step at {sd.clock(t_alert)}"


def render_spread(root, seed_type, seed, t_alert, key, flagged="step", controls=None, show=None):
    """The view for an alert on `seed` at `t_alert`, as known at the dashboard's clock. The alert exists once it is
    scored (sd.raised_at); the tree starts LOOK_BACK_H before the alert; nothing after the clock is used. With
    t_alert None, there is no alert: the tree starts at the first second of the data and is shown live. show fixes
    Live or When the alert was raised; None lets the user choose. Its own settings go in `controls`, the row that
    already holds how the start was chosen, if any."""
    clock_now = clock.ensure()
    if t_alert is None:
        start, raised, show = 1, 0, LIVE  # the first second of the data; no alert to wait for
    else:
        start, raised = sd.start_of(t_alert), sd.raised_at(t_alert)
    if clock_now < raised:
        who = seed if seed_type == "host" else f"account {seed}"
        st.info(f"No alert on {who} yet at {moment(clock_now)}. It will be raised at {moment(raised)}: it flags "
                f"{_flagged(t_alert, flagged)}, and alerts are scored by the {_period()}, so this view has no tree "
                "until then.")
        st.button("Set the clock to the alert", on_click=clock.set_to, args=(raised,), key=f"{key}_goto")
        return
    row = controls if controls is not None else st.container(horizontal=True, gap="medium")
    if show is None:
        show = row.radio("Show", [LIVE, AT_ALERT], horizontal=True, key=f"{key}_show",
                         help="Live follows the clock, as a dashboard that refreshes itself. The other keeps the "
                              "moment the alert was raised, as a fixed time range in a log search.")
    now = clock_now if show == LIVE else raised
    hops = row.radio("Hops", HOPS, horizontal=True, key=f"{key}_hops")
    modes = [PRIORITY, EVALUATION] if sd.has_labels(_con(root)) else [PRIORITY]
    mode = row.radio("Color by", modes, horizontal=True, key=f"{key}_color")
    soc_key = _soc_key(root)
    run = _soc_run(root, soc_key)
    isolated, reset = _cut_offs(run, now)
    nodes, beyond, reached_all, _, _ = _drawn(root, seed_type, seed, start, hops, now, soc_key)
    if nodes.empty:
        st.info(f"No remote logons from {'host' if seed_type == 'host' else 'account'} {seed} between "
                f"{sd.clock(start)} and {moment(now)}.")
        return

    labelled, seed_targets = (_targets(root, seed_type, seed, start, now, soc_key) if mode == EVALUATION
                              else (None, None))
    # A host clicked in the tree or on the strip narrows both lists to its branch (focus) and is marked in the tree
    # (picked). A row chosen in a list is marked there by name and narrows the other list, never its own, so nothing
    # moves under the pointer: a host chosen in the check list narrows the accounts to those of its branch, and is
    # marked in the tree and pulses, as it may be far from where the eye is; an account narrows the check list to the
    # hosts it reached, within the branch if one is chosen, and marks them in the tree. A click on the start, on empty
    # space or again on the host the lists are narrowed to drops it all, as does Clear, and each list then scrolls back
    # to what was chosen in it and lights it up once, so the place is not lost as the lists widen; a marked row clicked
    # again drops its own mark. A host or account the tree does not hold at this clock is let go.
    focus, picked, account, pulses, picks, trace = (f"{key}_{name}" for name in ("focus", "picked", "account",
                                                                                 "pulses", "picks", "trace"))
    order = sd.check_order(nodes, now, isolated)
    for name, held in ((focus, order["host"]), (picked, order["host"]), (account, order["src_user"])):
        if st.session_state.get(name) not in set(held):
            st.session_state[name] = None

    def clear():
        token = (st.session_state.get(trace) or {}).get("token", 0) + 1
        st.session_state[trace] = {"host": st.session_state[picked] or st.session_state[focus],
                                   "account": st.session_state[account], "token": token}
        st.session_state[focus] = st.session_state[picked] = st.session_state[account] = None

    def on_click(host):
        if host in ("", seed, st.session_state[focus]):
            clear()
        else:
            st.session_state[focus] = st.session_state[picked] = host
            st.session_state[account] = None

    branch = reached_through(order, seed, st.session_state[focus]) if st.session_state[focus] else None
    in_branch = order if branch is None else order[order["host"].isin(branch)]
    marked = tuple(sorted(in_branch.loc[in_branch["src_user"] == st.session_state[account], "host"]))
    fig, title, forms, subtitle, also = _figure(root, seed_type, seed, start, hops, mode, now,
                                                  st.session_state[picked], marked, soc_key, t_alert is not None)
    # The hosts reached since the clock's last step, faded in as the tree takes them in, so what the step added is
    # seen (a change is missed when nothing draws the eye to it). Only when the clock moved on over the same tree.
    seen, view = f"{key}_seen", (seed_type, seed, start, hops, show)
    last_view, last_now = st.session_state.get(seen, (None, None))
    fresh = list(order.loc[order["t_reached"] > last_now, "host"]) if last_view == view and last_now < now else []
    st.session_state[seen] = (view, now)
    # The tree with its title on the left and the lists beside it, both from the same top line, so a host is looked up
    # in both without scrolling. The strip heads the lists' column, on the first screen however tall the tree grows:
    # it changes with the clock, and a change out of sight is missed. The tree needs TREE_MIN_PX for its plot
    # (sd.PLOT_PX), the lists LISTS_PX, and they share the spare width: a wider tree only spreads its hops further
    # apart, while a wider strip shows time in more detail and the table cuts fewer columns. On a screen too narrow
    # for both, the lists wrap below the tree and take the whole width.
    # The settings above are a band of their own: more space above the title than between it and what it describes.
    # The lists' column stays in view as the page scrolls down a tall tree (sticky), so the strip and the list are
    # never out of sight: a host picked in the list can be scrolled to without losing the list. For that the column is
    # never taller than the screen: a list longer than the room left scrolls inside.
    # Streamlit sets a list's height on several boxes, which ones depending on its version: each is capped.
    tree_fig, strip_fig = split_figure(fig)
    # A host clicked narrows the list: when the list is out of sight, as below a tall tree on a narrow screen, the page
    # scrolls to it, so the change is seen: to the status line of the tab that is open. Not for a click that lists
    # every host again (the start, the same host).
    reveal = {"selector": f"[class*=st-key-{key}_status]", "skip": [seed, st.session_state[focus] or ""]}
    above = STICKY_TOP_REM * 16 + strip_fig.layout.height + LISTS_GAP_PX + TABS_PX + STATUS_PX + 24
    boxes = ", ".join(f".st-key-{key}_lists {box}" for box in (
        "[data-testid=stElementContainer]:has([data-testid=stDataFrame])",
        "[data-testid=stFullScreenFrame]:has([data-testid=stDataFrame])",
        "[data-testid=stDataFrame]", "[data-testid=stDataFrameResizable]"))
    st.html(f"<style>.st-key-{key}_body {{margin-top: {BAND_GAP_REM}rem}}"
            f" .st-key-{key}_body > div:first-child {{flex: {TREE_GROW} 1 {TREE_MIN_PX}px; min-width: {TREE_MIN_PX}px}}"
            f" .st-key-{key}_body > div:last-child {{flex: {LISTS_GROW} 1 {LISTS_PX}px; position: sticky;"
            f" top: {STICKY_TOP_REM}rem}}"
            f" .st-key-{key}_lists {{gap: {LISTS_GAP_PX}px}}"
            f" [class*=st-key-{key}_status] {{scroll-margin-top: {STICKY_TOP_REM}rem}}"
            f" [class*=st-key-{key}_status] button {{min-height: 1.5rem; padding-block: 0}}"
            f" [class*=st-key-{key}_follow_] {{display: none}}"
            f" [data-testid=stMainBlockContainer] {{padding-bottom: 1rem}}"
            f" {boxes} {{max-height: max({4 * 35 + 38}px, calc(100vh - {above:.0f}px)) !important}}</style>")
    with st.container(horizontal=True, gap="medium", key=f"{key}_body"):
        tree, lists = st.container(key=f"{key}_tree"), st.container(key=f"{key}_lists")
    with tree:
        st.markdown(heading(title, subtitle, also, forms), unsafe_allow_html=True)
        if run is not None:  # whenever the replay runs, so the tree does not move as cut-offs come and go
            hosts_in = set(order["host"]) | set(order["src_comp"]) | ({seed} if seed_type == "host" else set())
            accounts_in = set(order["src_user"]) | ({seed} if seed_type == "user" else set())
            # the tree without the replay (cached as well), counted up to the hops drawn as the title counts: hindsight,
            # so only in an evaluation
            without = len(_drawn(root, seed_type, seed, start, hops, now)[0]) if mode == EVALUATION else None
            st.caption(_soc_status(run, now, hosts_in, accounts_in, start, without), unsafe_allow_html=True)
        # changed in place as the clock moves, so the chart does not flash and what is below it does not jump
        live_chart(tree_fig, key=f"{key}_chart", config=CONFIG, on_click=on_click, reveal=reveal, fresh=fresh,
                   flash={"token": st.session_state.get(pulses, 0), "trace": "picked",
                          "keep": f".st-key-{key}_body > div:last-child"})
        st.caption(_notes(order, hops, beyond, labelled, seed_targets, start, reached_all,
                          clock_now if show == AT_ALERT else None))
    with lists:
        live_chart(strip_fig, key=f"{key}_strip", config=CONFIG, on_click=on_click, reveal=reveal)
    hosts, accounts = lists.tabs(["Check in this order", "Accounts used"])
    rows_px = _table_px(tree_fig.layout.height - strip_fig.layout.height - STATUS_PX)
    table = check_table(order, seed_type, seed, start, labelled, None if run is None else isolated, t_alert is not None)
    shown = table if branch is None else table[table["Host"].isin(branch)]
    if st.session_state[account]:
        shown = shown[shown["Host"].isin(marked)]
    # the accounts to reset for the branch of the host chosen in the check list, or else of the one clicked in the tree
    head = st.session_state[picked] or st.session_state[focus]
    reach = reached_through(order, seed, head) if head else None
    accts = accounts_table(order if reach is None else order[order["host"].isin(reach)],
                           None if run is None else reset)
    held, where = _one(len(marked), "host"), f" in {st.session_state[focus]}'s branch" if branch is not None else ""

    def narrowed(words, hosts):
        """The words for a list narrowed to a branch, then the hosts reached through the branch's first host."""
        if len(hosts) == 1:
            return f"{words}: no host was reached through it."
        return f"{words} and the {'host' if len(hosts) == 2 else f'{len(hosts) - 1} hosts'} reached through it."

    def status(tab, part, words):
        """What the list holds, in one line at the top of its tab, close above the list, with Clear right after the
        words: the list's toolbar, shown over its top right corner, never covers it."""
        line = tab.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{key}_status{part}")
        line.caption(words, width="content")
        line.button("Clear", key=f"{key}_clear{part}", type="tertiary", icon=":material/close:", on_click=clear,
                    disabled=not (st.session_state[focus] or st.session_state[picked] or st.session_state[account]))

    def row_of(frame, column, value):
        """The row number of `value` in a list, counted from 0, or -1."""
        rows = np.flatnonzero(frame[column].to_numpy() == value)
        return int(rows[0]) if len(rows) else -1

    def traced(frame, column, name):
        """The row in a list of what the last Clear let go, while nothing is chosen, for follow_row to show once."""
        if st.session_state[focus] or st.session_state[picked] or st.session_state[account]:
            return None
        let_go = st.session_state.get(trace) or {}
        row = row_of(frame, column, let_go.get(name))
        return {"row": row, "token": let_go["token"]} if row >= 0 else None

    # A cell clicked marks its row's host or account, or drops the mark when clicked again. Streamlit's own chosen cell
    # would stay at its row number as the list sorts again, over another row, so each click gives the lists a new key
    # and the cell goes: the mark, set by name, is what stays, and the list scrolls to keep it in view.
    count = st.session_state.get(picks, 0)

    def picked_in(listed, frame, column, state):
        cells = st.session_state[listed].selection.cells
        if cells:
            value = frame[column].iloc[cells[0][0]]
            st.session_state[state] = None if value == st.session_state[state] else value
        st.session_state[picks] = count + 1

    checklist = hosts.container(gap="xsmall")
    if st.session_state[account]:
        words = f"Only the {held} that {st.session_state[account]} reached{where}."
    elif branch is not None:
        words = narrowed(f"Only {st.session_state[focus]}", branch)
    elif st.session_state[picked]:
        words = f"{st.session_state[picked]} is marked in the tree."
    else:
        words = "Click a host in the tree to narrow this list."
    status(checklist, "", words)
    listed = f"{key}_hosts_{count}"

    def on_select():
        picked_in(listed, shown, "Host", picked)
        if st.session_state[picked]:
            st.session_state[pulses] = st.session_state.get(pulses, 0) + 1

    # column_order: a column dragged to a new place makes Streamlit hide any column added later (Red team target);
    # naming the columns brings them back whenever the set changes. # is pinned, so it stays narrow on a wide screen
    # instead of taking a share of the spare width.
    styled = _check_first_in_amber(shown) if mode == PRIORITY else shown.style
    checklist.dataframe(_marked(styled, "Host", st.session_state[picked]), hide_index=True,
                        width="stretch", height=rows_px(shown), column_order=list(shown.columns), key=listed,
                        on_select=on_select, selection_mode="single-cell",
                        column_config={"#": st.column_config.NumberColumn(pinned=True), **_table_columns(table)})
    with checklist:
        follow_row(f".st-key-{listed}", row_of(shown, "Host", st.session_state[picked]), key=f"{key}_follow_hosts",
                   trace=traced(shown, "Host", "host"))
    used = accounts.container(gap="xsmall")
    # The order is said where the list is read: an order told only in the help of the page is taken for another one
    # (the bars, each on its own scale, look sorted in one column only).
    if st.session_state[account]:
        # Its counts here are for the branch the list is narrowed to, while the tree and the check list hold every host
        # it reached: when they differ the words give both, so the two numbers are not read as one.
        here = int(accts.loc[accts["Account"] == st.session_state[account], "Hosts reached"].sum())
        words = (f"{here} of {st.session_state[account]}'s {_n(len(marked), 'host')}{where} "
                 f"{'is' if here == 1 else 'are'} in {head}'s branch; the tree marks all {len(marked)}."
                 if here < len(marked) else
                 f"The {held} that {st.session_state[account]} reached{where} "
                 f"{'is' if len(marked) == 1 else 'are'} marked in the tree.")
    elif reach is not None:
        words = narrowed(f"Only the {'account' if len(accts) == 1 else f'{len(accts)} accounts'} that reached {head}",
                         reach)
    else:
        words = ACCOUNTS_ORDER
    status(used, "_accounts", words)
    chosen = f"{key}_accounts_{count}"
    used.dataframe(_marked(accts.style, "Account", st.session_state[account]), hide_index=True, width="stretch",
                   height=rows_px(accts), key=chosen, selection_mode="single-cell",
                   on_select=lambda: picked_in(chosen, accts, "Account", account),
                   column_config={**_table_columns(accts), **_count_bars(accts)})
    with used:
        follow_row(f".st-key-{chosen}", row_of(accts, "Account", st.session_state[account]),
                   key=f"{key}_follow_accounts", trace=traced(accts, "Account", "account"))
    # Under the tree, in its column, and with little room under the page: what is below the tree is what pushes the
    # lists' column up at the end of the page, so with nothing there the column stays in view to the end.
    since = (f"from {sd.LOOK_BACK_H} h before the alert: the flagged step is often not the first move, and if the "
             "alerted host was itself reached in a spread, it was reached at most one window (24 h) before"
             if t_alert is not None else "since the data began (day 1): with no alert, nothing marks a later start")
    with tree.expander("How the tree and the order are built"):
        st.markdown(
            "- **Time:** only logons up to the dashboard's clock are used, as an analyst on shift would have them. "
            f"An alert exists once the detector has scored it, at the end of the {_period()} that holds what it "
            "flags (one step, or an hour from the alert queue). Live follows the clock; the other choice keeps the "
            "moment the alert was raised.\n"
            f"- **Hop 1:** every remote logon from the start host, or by the start account, {since}.\n"
            "- **Hop 2 and later:** only new edges, an account's first remote logon to that host, within 24 h after "
            "the source host was first reached. A host reached less than 24 h ago can still pass the spread on; "
            "it has a dark ring while such hosts are at most half of the tree (a mark on most hosts singles out "
            "none), and the strip's shade over the last 24 h counts them. Hops sets how far the tree is drawn.\n"
            "- Each host is reached once, at the earliest time any path that keeps these rules gets there. So the "
            "tree only grows as the clock moves: a host never changes its hop or time. Hosts that share a parent are "
            "stacked in check order, and the list keeps the hosts each relay reached together, in the relays' order, "
            "so the tree reads top to bottom like the list (a relay further out is listed with the other relays); "
            "hosts with no spread from them are a block of dots, one per host, in the same order.\n"
            "- **Order:** hosts the spread went on from, most hosts reached through them first; then the hosts they "
            "reached, those of each in the same order; then hosts reached by an account's first logon there; then "
            "hosts the account had logged on to before. Otherwise the most recently reached first.\n"
            "- **Accounts used:** the account of the logon that reached each host; accounts that reached hosts in "
            "the last 24 h come first, as they were used in the spread lately, then those on the paths to check "
            "first, then those that reached the most hosts. Each bar is a count against the largest in its column.\n"
            "- **Clicks:** a host clicked in the tree or on the strip narrows both lists to it and the hosts reached "
            "through it. A row chosen in a list leaves that list as it is and narrows the other: a host to the "
            "accounts of its branch, an account to the hosts it reached; either is marked in the tree with its path. "
            "A row clicked again drops its mark; the start, empty space in the tree or Clear drop everything, and "
            "each list scrolls back to what was chosen in it and lights it up once.\n"
            "- **Time strip:** how many hosts had been reached at each moment, from the tree's start to the clock: "
            "one step per host, so a steep rise is a burst and a flat line is a lull. The shaded part is the last "
            "24 h, when the hosts reached can still pass the spread on. Each host to check first is a dot on its own "
            "step of the line. Times are relative days of the LANL data, not calendar dates.\n"
            "- **SOC:** with the SOC replay (docs/soc-loop.md), the tree leaves out the logons its cut-offs blocked. "
            "A host isolated now is drawn as a lock (the lists have it before the name) and can no longer pass the "
            "spread on; the line over the tree says until when. On the strip, a dark line and bar "
            "mark when the start itself was isolated or reset, and a hover on the line says until when: the count "
            "before it stays as it was.\n"
            "- **Red team label (evaluation):** red marks hosts the red team had logged on to by then, from any of "
            "its start hosts; with the SOC replay, only by its logons the cut-offs did not block.")


def render_from_context(ctx, key="v5_ctx"):
    """From a V3 alert: InvestigationContext(entity_type, entity_id, time_seconds)."""
    root = _root_or_stop()
    if root is not None:
        render_spread(root, ctx.entity_type, ctx.entity_id, int(ctx.time_seconds), key, flagged="hour")


def _alerts_on(root, seed_type, seed, now):
    """{raised_at: words} for the alerts on this host or account raised by `now`, newest first: the SOC replay's, so
    the same alerts V3 lists under the session's budget, with what is known of each then. None without the
    replay's inputs."""
    run = _soc_run(root, _soc_key(root))
    if run is None:
        return None
    a = soc.alerts_as_of(run, now)
    a = a[(a["kind"] == ("account" if seed_type == "user" else "host")) & (a["entity"] == seed)]
    a = a.sort_values("raised_at", ascending=False)
    return {int(r): f"raised {moment(int(r))}, {s}" for r, s in zip(a["raised_at"], a["status"])}


@st.cache_data(show_spinner=False, max_entries=4)
def _first_seen(root, seed_type):
    """Every host or account in the curated edge table, sorted, with when it first shows in a logon; None without the
    table. Read once: the list at each step of the clock is a cut of it."""
    edge = Path(root) / "curated" / "edge.parquet"
    if not edge.is_file():
        return None
    columns = ["src_user"] if seed_type == "user" else ["src_comp", "dst_comp"]
    union = " UNION ALL ".join(f"SELECT {c} AS name, first_time FROM read_parquet(?)" for c in columns)
    return _con(root).execute(f"SELECT name, min(first_time) AS first FROM ({union}) WHERE name IS NOT NULL "
                              "GROUP BY name ORDER BY name", [str(edge)] * len(columns)).df()


def _take_listed(key, root, seed_type):
    """A name typed in the custom start's search and taken with Enter, put back as the listed name it stands for
    (_matches) when there is one: the box then shows that name, and the list marks it when opened again."""
    typed = st.session_state.get(key)
    found = _matches(typed, _inventory(root, seed_type, clock.now()) or []) if typed else []
    if len(found) == 1:
        st.session_state[key] = found[0]


def _inventory(root, seed_type, now):
    """Every host or account seen in a logon up to `now`, sorted, from the curated edge table; None without it. The
    list grows as the logs show new ones, as an inventory fed from the logs does; nothing leaves it, as the data
    records no machine or account being retired."""
    seen = _first_seen(root, seed_type)
    return None if seen is None else seen.loc[seen["first"] <= int(now), "name"].tolist()


def _matches(seed, names):
    """The inventory's names that a name typed in the custom start's search stands for: itself, case aside, or else
    every name holding it, as the search's list shows them. Enter takes the text as typed, not the list's first."""
    if seed in names:
        return [seed]
    typed = seed.strip().lower()
    return [n for n in names if n.lower() == typed] or [n for n in names if typed in n.lower()]


def _root_or_stop():
    root = sd.data_root()
    if root is None:
        st.error("Set LANL_OUT to the data folder (the one holding clean/ and analysis/).")
        return None
    if not sd.remote_logon_path(root).exists():
        st.error(f"{sd.remote_logon_path(root)} not found. Build it once with "
                 f"`python analysis/spread.py --out {root}` (about a minute).")
        return None
    return str(root)


def choose_start(root, key):
    """The start when no alert from the queue is followed, for V5 and V6, on one row that wraps on a narrow page: a
    red team example, or any host or account seen up to the clock, live from day 1 or at one of the replay's alerts
    on it. Returns (seed_type, seed, t_alert, flagged, show, row) for render_spread, t_alert None for live; None,
    after saying why, while there is nothing to draw."""
    con = _con(root)
    examples = {}
    if sd.has_labels(con):
        for s in red_team_seeds(con).itertuples():
            label = f"Red team host {s.seed}, first labelled step {sd.clock(s.t0)} (evaluation)"
            examples[label] = ("host", s.seed, int(s.t0))
    row = st.container(horizontal=True, gap="medium", key=f"{key}_controls")
    choice = row.selectbox("Start from", ["Custom", *examples], key=f"{key}_start", width=START_PX,
                           help="Custom: any host or account seen so far. A red team example starts as if an alert "
                                "had been raised on its host at its first labelled step (evaluation).")
    if choice != "Custom":
        seed_type, seed, t_alert = examples[choice]
        return seed_type, seed, t_alert, "step", None, row
    seed_type = row.selectbox("Start type", ["host", "user"], key=f"{key}_type", width=130,
                              format_func={"host": "Host", "user": "Account"}.get)
    word = "host" if seed_type == "host" else "account"
    now = clock.ensure()
    names = _inventory(root, seed_type, now)
    if names is None:  # no curated edge table: type the name
        seed = row.text_input(word.capitalize(), key=f"{key}_seed_{seed_type}", width=200).strip()
    else:
        # a name typed that is not in the list is kept, so the page can say so; without accept_new_options Enter
        # drops it and keeps the last choice, as if it had been taken
        seed = row.selectbox(word.capitalize(), names, index=None, key=f"{key}_seed_{seed_type}", width=200,
                             accept_new_options=True, disabled=not names, on_change=_take_listed,
                             args=(f"{key}_seed_{seed_type}", root, seed_type),
                             placeholder=f"Search {len(names):,} {word}s",
                             help=f"Every {word} seen in a logon up to the clock. Type part of its name.")
    show = row.radio("Show", [LIVE, AT_ALERT], horizontal=True, key=f"{key}_custom_show",
                     help=f"Live: the {word}'s spread from day 1 up to the clock. The other: its spread as it stood "
                          f"when one of its alerts was raised, from {sd.LOOK_BACK_H} h before the alert.")
    if names is not None and not names:
        st.info(f"No logon is known yet at {moment(now)}. Move the clock on to search the {word}s seen by then.")
        return None
    if not seed:
        st.info(f"Choose the {word} to start from.")
        return None
    if names is not None:  # without the inventory the name is taken as typed
        found = _matches(seed, names)
        if len(found) != 1:
            seen = f"seen in a logon up to {moment(now)}"
            st.warning(f"{len(found):,} {word}s {seen} have {seed} in their names. Pick one from the list."
                       if found else f"No {word} {seen} has {seed} in its name. Check the name and the start type.")
            return None
        seed = found[0]
    if show == LIVE:
        return seed_type, seed, None, "step", LIVE, row
    raised = _alerts_on(root, seed_type, seed, now)
    if raised is None:
        st.info("The alerts come from the SOC replay, and its inputs are missing: "
                f"{', '.join(sr.missing_inputs(root))}. See docs/soc-loop.md.")
        return None
    if not raised:
        st.info(f"No alert on {word} {seed} by {moment(now)}.")
        return None
    picked = row.selectbox("Alert", list(raised), key=f"{key}_alert_{seed_type}", width=280, format_func=raised.get)
    return seed_type, seed, picked - sd.ALERT_EVERY + 1, "hour", AT_ALERT, row


def render():
    if not clock.in_shell():
        st.header("V5 · Spread tree")
    root = _root_or_stop()
    if root is None:
        return
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and st.toggle("Start from the alert selected in the alert queue", value=True, key="v5_use_ctx"):
        st.caption(f"Alert from the alert queue on {'host' if ctx.entity_type == 'host' else 'account'} "
                   f"**{ctx.entity_id}**: it flags {_flagged(int(ctx.time_seconds), 'hour')}.")
        render_from_context(ctx)
        return
    start = choose_start(root, "v5")
    if start is not None:
        seed_type, seed, t_alert, flagged, show, row = start
        render_spread(root, seed_type, seed, t_alert, key="v5_manual", flagged=flagged, controls=row, show=show)
