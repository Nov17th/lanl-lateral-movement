"""V5, the spread graph: from one alerted host or account, which hosts had been reached by now, through which ones the
spread went on, when, and so which hosts and accounts to check first. Everything comes from the logons known at the
dashboard's clock (dashboard.clock): the tree, a timeline strip, the check list and the accounts used. An evaluation
mode compares the tree with the red team labels known by then."""
import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import clock
from dashboard import spread_data as sd
from dashboard.clock import moment
from dashboard.live_chart import live_chart
from dashboard.style import AMBER, style_figure

PRIORITY, EVALUATION = "Check order", "Red team label (evaluation)"
LIVE, AT_ALERT = "Live", "When the alert was raised"
HOPS = (2, 3)  # one hop is not offered: telling which hosts the spread went on from needs the next hop
# One colour per group, in check order. Priority is ordinal, so the groups step in lightness (L* 47, 64, 81), and
# only the group to check first gets a hue: a few lightness steps are all the eye tells apart on small dots, and a
# single hue among greys pops out. In check order, shape says how the host was reached: circle a first logon there,
# square an account that had logged on there before. In evaluation, every host is a circle and only colour speaks.
GROUPS = {
    PRIORITY: [("Check first: on a path that went further", AMBER),
               ("Then: no spread from it, first logon there", "#929cab"),
               ("Last: no spread from it, logged on there before", "#c3cad4")],
    EVALUATION: [("Red team targets", "#b91c1c"), ("Not labelled", "#a3acb9")],
}
ROOT_COLOR, BRACKET_COLOR, EDGE_COLOR, PATH_COLOR = "#172033", "#94a3b8", "#dfe4ea", "#a3adbb"
MAX_TEXT = 60  # above this many hosts drawn one by one, names show on hover only
SIZE, DOT = 10, 6  # a host drawn on its own, a host as a dot in a block
LABEL_LINE_PX, LABEL_CHAR_PX = 16, 6.0  # a line of a block's label (12 px text) and a character of it, at most
# A white halo, so a name stays readable where an edge passes under it (above a relay, its incoming edge does);
# a few stacked shadows, as one soft shadow leaves the edge showing through the letters.
HALO = "0 0 1px white, 0 0 2px white, 0 0 2px white, 0 0 3px white, 0 0 4px white"
# A host reached less than 24 h before Now can still pass the spread on: a dark ring, not a bigger mark, because
# size reads as an amount. The same rule (24 h after a host is reached) decides which logons the tree follows.
OPEN_COLOR = "#111827"
TOP_PX, BOTTOM_PX = 30, 44  # the column headers above; the strip's time axis below
KEY_PX = 26  # a line above the column headers for what the shapes mean, when no block's label says it; nearer
# the subtitle than the headers, as it explains the tree and is not a column's header (lecture 8, proximity)
SHAPE_COLOR = "#64748b"  # the shape key's symbols: grey, as the key is about shape, which every colour shares
GAP_PX, LINE_PX = 66, 16  # above the timeline strip, for its two-line label; a third line when it has dots
NOTE_PX = 12  # between the strip's top line and the text above it, so the text reads as its label, not its data
STRIP_LEFT = 0.09  # the strip starts here, leaving room on its left for its scale ("415 hosts")
CURVE_COLOR, CURVE_PX = "#64748b", 90  # the strip's line and its height
BAND_COLOR = "#eef1f5"  # the last 24 h on the strip, when a host reached can still pass the spread on
# The toolbar keeps only "download as PNG", for an incident report; zoom and pan would only lose the view.
CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["zoom", "pan", "select", "lasso2d", "zoomIn", "zoomOut",
                                                            "autoScale", "resetScale"]}


def _host_hover(r, labelled):
    n = int(r.n_logon)
    how = "First logon by this account here" if r.is_new else "Account had logged on here before"
    count = f"{n} logon{'s' if n != 1 else ''} on this path"
    lines = [f"<b>{r.host}</b>: {r.why}", f"Hop {r.hop}, reached {sd.clock(r.t_reached)}",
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
    """Exactly ROW_PX per row, with no cap and no floor: squeezing rows would make names and the dots of a block
    overlap, and stretching them would draw a small tree looser than a big one, so the same shape would look different
    (lecture 14: minimise the drawing area; trees of the same structure look the same)."""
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
        pts["group"] = np.select([pts["tier"] <= 2, pts["tier"] == 3], [0, 1], 2)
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
            x, tick = row.x_bracket, (row.hop - row.x_bracket) / 2
            lines[path][0].extend([px, x, None])
            lines[path][1].extend([py, row.y, None])
            bx += [x + tick, x, x, x + tick, None]
            by += [row.top, row.top, row.bottom, row.bottom, None]
        else:
            lines[path][0].extend([px, row.hop, None])
            lines[path][1].extend([py, row.y, None])
    return lines[False], lines[True], (bx, by)


def _key(color, circle):
    """A coloured symbol for text: the colour and shape of the dots it names, so the label is the legend."""
    return f"<span style='color:{color}'>{'●' if circle else '■'}</span>"


RING_KEY = f"<span style='color:{OPEN_COLOR}'>◯</span>"


def _rings_drawn(pts):
    """A ring marks the hosts that can still spread only while they are at most half of them: a mark most hosts have
    singles out none (right after an alert nearly every host can still spread), so then the subtitle alone says it."""
    return 0 < int(pts["open"].sum()) <= len(pts) / 2


def _block_labels(shapes, pts, mode):
    """Per block, a label beside it: how many dots, then one line per kind of dot (group and shape) in its own colour
    and shape, and how many can still spread, so the label is the legend."""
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
        if n_open and _rings_drawn(pts):
            label += f"<br>{RING_KEY} {n_open} can still spread (last 24 h)"
        xs.append(b.x_end + 0.02)
        ys.append(b.top)
        text.append(label)
    return xs, ys, text


def _shape_key(pts, mode):
    """What circle and square mean, for a line above the tree, when a host drawn on its own has a shape that no
    block's label explains (a block's label is the legend of its own dots). Empty otherwise, and in evaluation, where
    every host is a circle and only colour speaks."""
    if mode != PRIORITY:
        return ""
    explained = set(pts.loc[pts["dot"], "circle"])
    alone = set(pts.loc[~pts["dot"], "circle"])
    if not alone - explained:
        return ""
    words = {True: "first logon there", False: "logged on there before"}
    return "Shape: " + "&nbsp;&nbsp;&nbsp;".join(f"{_key(SHAPE_COLOR, c)} {words[c]}" for c in (True, False)
                                                  if c in alone | explained)


def _span(shapes, ltext, hops):
    """How many hops wide the tree's x range must be so each block's label fits beside its block on the narrowest
    plot (sd.PLOT_PX): left of the block its column, then the block (BLOCK_COLS dots DOT_PX apart), then the label.
    A block in the last column, or a wide label, needs more room than the usual hops + 1.4."""
    span = hops + 1.4
    for hop, text in zip(shapes.loc[shapes["kind"] == "block", "hop"], ltext):
        width = LABEL_CHAR_PX * max(len(re.sub(r"<[^>]+>", "", line)) for line in text.split("<br>"))
        room = sd.PLOT_PX - sd.BLOCK_COLS * sd.DOT_PX - 16 - width  # pixels left of the block's column
        span = max(span, (hop + 0.7) * sd.PLOT_PX / room)
    return span


def _stretch(shapes, members, factor):
    """Widen every block about its column by factor, so its dots stay DOT_PX apart on a wider x range."""
    shapes, members = shapes.copy(), members.copy()
    block = shapes["kind"] == "block"
    hop = shapes.loc[block, "hop"]
    for col in ("x_bracket", "x_end"):
        shapes.loc[block, col] = hop + (shapes.loc[block, col] - hop) * factor
    column = members["block"].map(dict(zip(shapes.loc[block, "id"], hop)))
    members["x"] = column + (members["x"] - column) * factor
    return shapes, members


def _strip_axis(start, now):
    """Ticks for the time strip, chosen by how long it spans. Every label sits under its own tick, which marks a
    moment: from 3 days on, the start of a day ("day 5" where day 5 begins), with a short light tick where each other
    day begins; under 3 days, 00:00, 06:00 and so on. A label in the middle of its day was tried: once labels skip
    days, it sat among several equal ticks and was about as wide as a day, so it pointed at none of them."""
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
    """'one host' for a single one, as in 'the one host it went through'; '3 hosts' otherwise."""
    return f"one {word}" if count == 1 else _n(count, word)


def tree_title(seed_type, seed, order, now, beyond=0, start=None):
    """The finding as known at `now`: how many hosts, how many of them in the last 24 h (whether it is still going:
    left out within a day of the alert while every host is recent anyway), through how many the spread
    went on, and whether it has stopped (nothing can still spread and nothing lies past the hops drawn) or goes on
    (beyond = hosts one hop further)."""
    who = seed if seed_type == "host" else f"account {seed}"
    recent = int(order["open"].sum())
    # Within a day of the alert every host is recent anyway, so "all in the last 24 h" says nothing then
    young = start is not None and int(now) - int(start) < sd.WINDOW + sd.LOOK_BACK_H * 3600
    pace = ("" if not recent or (recent == len(order) and young) else " in the last 24 h" if recent == len(order)
            else f", {recent} of them in the last 24 h")
    head = f"By {moment(now)}, {who} had reached {_n(len(order), 'host')}{pace}"
    relays, still = int((order["tier"] == 1).sum()), bool(recent)
    if not relays and not beyond and len(order) == 1:
        tail = "the spread has gone no further yet" if still else "the spread went no further from that host"
    elif not relays and not beyond:
        tail = "none has spread further yet" if still else "none of them spread further"
    else:
        hops = int(order["hop"].max())
        went = f"the spread went on through {relays} of them" if relays else "the spread went on"
        # Facts as of `now`, not a forecast: the start host can still reach new hosts at hop 1 later on, so
        # nothing here says the spread "stopped"; "continues" only while a host reached can still pass it on.
        tail = went + (f" and continues past hop {hops}" if beyond and still else f" and past hop {hops}" if beyond
                       else " so far" if still else f", no further than hop {hops}")
    return f"{head}; {tail}"


def _used(n):
    return f"{_n(n, 'account')} {'was' if n == 1 else 'were'} used"


def tree_subtitle(order, seed_targets=None, labelled=None, seed="", reached_all=None):
    """What to do with the tree, with the colour it refers to written into the words (no separate legend): which
    hosts to check first, or in evaluation how many reached hosts are red team targets and how many of the red team's
    targets from this start the tree found, both as known at Now. Ends with the legend of the rings, when drawn.
    reached_all: every host the tree reached, past the hops drawn too (a target found at a further hop is found)."""
    # The rings' legend, without their count: rings are drawn only while such hosts are at most half the tree, and
    # then the title already says how many ("N of them in the last 24 h").
    ring = f". {RING_KEY} can still spread (reached in the last 24 h)" if _rings_drawn(order) else ""
    if seed_targets is not None:
        reached = set(order["host"])
        key = _key(GROUPS[EVALUATION][0][1], True)
        hit = len(reached & (labelled or set()))
        found, aim = len(seed_targets & (reached_all or reached)), len(seed_targets)
        found = (f". The red team had reached no host from {seed} by then" if not aim else
                 f". The tree found the one host the red team had reached from {seed}" if found == aim == 1 else
                 f". The tree found both hosts the red team had reached from {seed}" if found == aim == 2 else
                 f". The tree found all {_n(aim, 'host')} the red team had reached from {seed}" if found == aim else
                 f". The tree found {found} of the {_n(aim, 'host')} the red team had reached from {seed}")
        if len(reached) == 1:
            head = f"{key} The one host reached is {'a' if hit else 'not a'} red team target"
        else:
            verb = "is a red team target" if hit == 1 else "are red team targets"
            head = f"{key} {hit} of the {len(reached)} hosts reached {verb}"
        return head + found + ring + "."
    tiers = order["tier"].value_counts()
    if tiers.get(1, 0):
        n = order.loc[order["tier"] <= 2, "src_user"].nunique()
        key = f"<span style='color:{GROUPS[PRIORITY][0][1]}'><b>● Check first</b></span>"
        they = "they" if tiers.get(1, 0) > 1 else "it"
        return (f"{key}: the {_one(int(tiers.get(1, 0)), 'host')} it went through and the "
                f"{_one(int(tiers.get(2, 0)), 'host')} {they} reached. {_used(n)} on these paths" + ring + ".")
    key = _key(GROUPS[PRIORITY][1][1], True)
    first = int(tiers.get(3, 0))
    lead = (f"Start with the {key} {_one(first, 'host')} reached by a first logon there" if first else
            "The one host was reached by an account that had logged on there before" if len(order) == 1 else
            "Every host was reached by an account that had logged on there before")
    return f"{lead}. {_used(order['src_user'].nunique())}" + ring + "."


def build_figure(shapes, members, order, start, now, mode=PRIORITY, labelled=None, seed_type="host"):
    """The tree known at `now`, with the time strip under it: how many hosts had been reached at each moment from the
    tree's start to `now`, one step per host, and a dot on the step of each host to check first."""
    hops = int(shapes["hop"].max())
    span = _span(shapes, _block_labels(shapes, _points(shapes, members, order, mode, labelled), mode)[2], hops)
    if span > hops + 1.4:  # room for a block's label: a wider x range, and blocks widened to keep their dots apart
        shapes, members = _stretch(shapes, members, span / (hops + 1.4))
    pts = _points(shapes, members, order, mode, labelled)
    # The strip counts hosts reached up to each moment: a step of one at the second each host was reached, flat up to
    # `now`. Nothing is binned, so nothing depends on a bar width, and as the clock moves on the line drawn so far
    # keeps its shape (the tree known at T is the final tree cut at T); only the axes stretch. Its slope is the pace.
    times = np.sort(pts["t_reached"].to_numpy())
    total = len(times)
    curve_x = sd.to_day(np.concatenate([[start], times, [now]]))
    curve_y = np.concatenate([[0], np.arange(1, total + 1), [total]])
    curve_hover = (["start of the tree"] + [f"{_n(k, 'host')} reached by {sd.clock(t)}" for k, t in enumerate(times, 1)]
                   + [f"{_n(total, 'host')} reached by {moment(now)}"])
    step = np.empty(total, dtype=int)  # each host's step on the line: its rank by the time it was reached
    step[np.argsort(pts["t_reached"].to_numpy(), kind="stable")] = np.arange(1, total + 1)
    first = (pts["group"].to_numpy() == 0) & (mode == PRIORITY)
    gap_px = GAP_PX + (LINE_PX if first.any() else 0)
    named = pts[~pts["dot"]] if int((~pts["dot"]).sum()) <= MAX_TEXT else pts.iloc[:0]
    # names above relays sit in the gap the layout leaves for them; other names to the right of their host
    named = named.assign(position=np.where(named["host"].isin(shapes["parent"]), "top center", "middle right"))
    light, path, (bx, by) = _edges(shapes, order)
    root = shapes[shapes["kind"] == "root"]
    rings = pts[pts["open"]] if _rings_drawn(pts) else pts.iloc[:0]

    traces = [
        go.Scatter(x=light[0], y=light[1], mode="lines", line={"color": EDGE_COLOR, "width": 1}, hoverinfo="skip"),
        go.Scatter(x=path[0], y=path[1], mode="lines", line={"color": PATH_COLOR, "width": 1.2}, hoverinfo="skip"),
        go.Scatter(x=bx, y=by, mode="lines", line={"color": BRACKET_COLOR, "width": 1.5}, hoverinfo="skip"),
        go.Scatter(x=root["hop"], y=root["y"], mode="markers+text", text=list(root["id"]), textposition="middle left",
                   marker={"symbol": "diamond", "size": 16, "color": ROOT_COLOR}, hoverinfo="text",
                   hovertext=["The alerted host" if seed_type == "host" else "The alerted account"]),
    ]
    for g, (name, color) in enumerate(GROUPS[mode]):
        part = pts[pts["group"] == g]
        traces.append(go.Scatter(
            x=part["x"], y=part["y"], mode="markers", name=name, hoverinfo="text", hovertext=part["hover"],
            marker={"size": [DOT if d else SIZE for d in part["dot"]], "color": color,
                    "symbol": ["circle" if c else "square" for c in part["circle"]],
                    "line": {"color": "white", "width": [0.5 if d else 1 for d in part["dot"]]}}))
    traces.append(go.Scatter(x=rings["x"], y=rings["y"], mode="markers", hoverinfo="skip",
                             marker={"symbol": "circle-open", "color": OPEN_COLOR,
                                     "size": np.where(rings["dot"], DOT + 4, SIZE + 6),
                                     "line": {"width": np.where(rings["dot"], 1, 2)}}))
    traces.append(go.Scatter(x=named["x"], y=named["y"], text=named["host"], textposition=named["position"],
                             mode="markers+text", hoverinfo="skip", marker={"size": SIZE, "opacity": 0},
                             textfont={"size": 12, "shadow": HALO}))
    lx, ly, ltext = _block_labels(shapes, pts, mode)
    traces.append(go.Scatter(x=lx, y=ly, text=ltext, mode="text", textposition="bottom right",
                             textfont={"size": 12, "color": "#475569"}, hoverinfo="skip"))
    # A line, not a filled area: the area under a running count stands for no quantity (proportional ink).
    traces.append(go.Scatter(xaxis="x2", yaxis="y2", x=curve_x, y=curve_y, mode="lines", line_shape="hv",
                             line={"color": CURVE_COLOR, "width": 1.5}, hoverinfo="text", hovertext=curve_hover))
    # Each host to check first is a dot on its own step of the line, at the moment it was reached and the count it
    # brought the line to. A rug under the line was tried: hosts to check first come in bursts (16 within 4 h on day
    # 6 for C17693), so its stacked dots outgrew the strip. On the line nothing stacks; dots of a burst overlap, so
    # they are partly transparent (overlaps read darker) and the count is given in words.
    dotted = pts[first]
    traces.append(go.Scatter(xaxis="x2", yaxis="y2", mode="markers", x=sd.to_day(dotted["t_reached"].to_numpy()),
                             y=step[first], cliponaxis=False,
                             marker={"size": 7, "color": GROUPS[mode][0][1], "opacity": 0.7, "line": {"width": 0},
                                     "symbol": ["circle" if c else "square" for c in dotted["circle"]]},
                             hoverinfo="text", hovertext=dotted["hover"]))
    fig = go.Figure(data=traces)

    labels = list(zip(ly, ltext))
    tree_px = _tree_px(shapes, labels)
    area = tree_px + gap_px + CURVE_PX
    shape_key = _shape_key(pts, mode)
    top = TOP_PX + (KEY_PX if shape_key else 0)
    height = top + area + BOTTOM_PX
    per_hop = order.groupby("hop").size()
    for k in range(hops + 1):  # column headers written on the chart instead of axis ticks
        text = "Start" if k == 0 else f"Hop {k}: {_n(int(per_hop.get(k, 0)), 'host')}"
        fig.add_annotation(x=k, y=1, yref="paper", text=f"<b>{text}</b>", showarrow=False, yanchor="bottom",
                           yshift=4, font={"size": 13, "color": "#475569"})
    if shape_key:  # a line of its own above the column headers, left aligned with the chart
        fig.add_annotation(x=0, xref="paper", xanchor="left", xshift=-20, y=1, yref="paper", yanchor="bottom",
                           yshift=4 + KEY_PX, text=shape_key, showarrow=False, align="left", borderpad=0,
                           font={"size": 12, "color": "#475569"})
    half, last = sd.clock(times[(total - 1) // 2]), sd.clock(times[-1])
    when = (f"The one host was reached at {last}." if total == 1 else
            f"All of them at {last}." if sd.clock(times[0]) == last else
            f"Half of them, and the last, by {last}." if half == last else
            f"Half of them by {half}, the last at {last}.")
    n_first = int(first.sum())
    key = ("" if not n_first else f"<br><span style='color:{GROUPS[mode][0][1]}'>●</span> marks the step of "
           + ("the one host" if n_first == 1 else "each host") + " to check first.")  # how many: the subtitle
    fig.add_annotation(x=0, y=1, xref="x2 domain", yref="y2 domain", xanchor="left", yanchor="bottom", yshift=NOTE_PX,
                       showarrow=False, align="left", font={"size": 12, "color": "#475569"},
                       text=f"<b>Running total of hosts reached</b> since {sd.clock(start)}.<br>{when}{key}")
    # The last 24 h, the hosts that can still spread (the ringed ones), shaded once that is at most half the strip;
    # before then most of the strip would be shaded and the shade would single out nothing. Its label sits above the
    # strip, over the shade: the shade can be narrower than its label.
    if int(now) - int(start) >= 2 * sd.WINDOW:
        fig.add_shape(type="rect", xref="x2", yref="y2 domain", x0=sd.to_day(now - sd.WINDOW), x1=sd.to_day(now),
                      y0=0, y1=1, fillcolor=BAND_COLOR, line={"width": 0},
                      layer="below")
        fig.add_annotation(x=sd.to_day(now), y=1, xref="x2", yref="y2 domain", xanchor="right", yanchor="bottom",
                           yshift=NOTE_PX, showarrow=False, font={"size": 12, "color": "#64748b"},
                           text="shaded: the last 24 h")
    # A line at the top count, like the zero line at the bottom: without it the strip had no visible top, the text
    # above it read as part of the data area (lecture 8, proximity) and "N hosts" marked nothing. Two lines, not a
    # box: sides would add ink that says nothing (lecture 11, data-ink).
    fig.add_shape(type="line", xref="x2 domain", yref="y2 domain", x0=0, x1=1, y0=1, y1=1,
                  line={"color": "#cbd5e1", "width": 1})
    style_figure(fig)
    fig.update_layout(  # the title and subtitle are page text above the chart (see heading), so they wrap to its width
        height=height, showlegend=False,
        xaxis={"range": [-0.7, span - 0.7], "visible": False, "fixedrange": True},
        yaxis={"range": _y_range(shapes, labels), "visible": False, "domain": [(gap_px + CURVE_PX) / area, 1],
               "fixedrange": True},
        xaxis2={"anchor": "y2", "domain": [STRIP_LEFT, 1], "range": [sd.to_day(start), sd.to_day(now)],
                "tickfont": {"size": 12, "color": "#64748b"}, "showgrid": False, "zeroline": False,
                "showline": False, "fixedrange": True,
                # no automargin: a tick label at either end of the strip fits the 20 px margin, and letting it widen
                # the margin moved the whole chart a few pixels off the left edge the title and the key share
                "automargin": False, "tickmode": "array", **_strip_axis(start, now)},
        yaxis2={"anchor": "x2", "domain": [0, CURVE_PX / area], "range": [0, max(total, 1)],
                "tickvals": [0, max(total, 1)], "ticktext": ["0", _n(total, "host")],
                "tickfont": {"size": 12, "color": "#64748b"}, "showgrid": False,
                "zeroline": True, "zerolinecolor": "#cbd5e1", "zerolinewidth": 1, "fixedrange": True},
        margin={"l": 20, "r": 20, "t": top, "b": BOTTOM_PX},
    )
    return fig


@st.cache_resource
def _store(root):
    return sd.connect(root)


@st.cache_resource(show_spinner="Fetching the logons…", max_entries=32)  # shared, never changed: no copy per run
def _events(root, seed_type, seed, start):
    return sd.events(_store(root), seed_type, seed, start)


@st.cache_data(show_spinner=False, max_entries=64)
def _drawn(root, seed_type, seed, start, hops, now):
    """The hosts up to `hops` known at `now`, how many lie further out, and every host reached. Cached: the chart and
    the lists below it use the same tree, and each step of the clock would otherwise build it twice."""
    nodes = sd.tree_at(_events(root, seed_type, seed, start), seed_type, seed, start, now)
    drawn = nodes[nodes["hop"] <= hops].reset_index(drop=True)
    return drawn, int((nodes["hop"] > hops).sum()), frozenset(nodes["host"])


@st.cache_data
def _targets(root, seed_type, seed, start, now):
    return sd.red_team_targets(_store(root), seed_type, seed, start, now)


@st.cache_data(show_spinner=False, max_entries=64)
def _figure(root, seed_type, seed, start, hops, mode, now):
    """(figure, title, subtitle) for the tree known at `now`."""
    nodes, beyond, reached_all = _drawn(root, seed_type, seed, start, hops, now)
    order = sd.check_order(nodes, now)
    labelled = seed_targets = None
    if mode == EVALUATION:
        labelled, seed_targets = _targets(root, seed_type, seed, start, now)
    shapes, members = sd.layout(order, seed)
    return (build_figure(shapes, members, order, start, now, mode, labelled, seed_type),
            tree_title(seed_type, seed, order, now, beyond, start),
            tree_subtitle(order, seed_targets, labelled, seed, reached_all))


def heading(title, subtitle):
    """The chart's title and subtitle as page text: the browser wraps them to the width of the page, where a title
    drawn in the chart (Plotly does not wrap) had to be broken at a fixed number of characters."""
    # pretty: a line that wraps does not leave one word alone on its last line
    return (f"<div style='font-size:1.1rem;font-weight:700;color:#172033;line-height:1.4;text-wrap:pretty'>{title}"
            f"</div><div style='font-size:0.9rem;color:#475569;line-height:1.5;margin-top:0.15rem;text-wrap:pretty'>"
            f"{subtitle}</div>")


def _when(seconds):
    """Like sd.clock, with a two-digit day, so the column sorts in time order when clicked."""
    s = int(seconds) - 1
    return f"day {s // sd.DAY + 1:02d} {s % sd.DAY // 3600:02d}:{s % 3600 // 60:02d}"


def check_table(order, seed_type, seed, start, labelled=None):
    """The check list: the start host first (for a host alert), then every host in check order."""
    rows = order.assign(reached=order["t_reached"].map(_when))[["host", "why", "reached", "src_comp", "src_user"]]
    if seed_type == "host":
        first = pd.DataFrame([{"host": seed, "reached": "",
                               "why": f"the alerted host; the tree starts at {sd.clock(start)}, "
                                      f"{sd.LOOK_BACK_H} h before the alert", "src_comp": "", "src_user": ""}])
        rows = pd.concat([first, rows], ignore_index=True)[rows.columns]  # the list's column order
    table = rows.rename(columns={"host": "Host", "why": "Why", "reached": "Reached", "src_comp": "From host",
                                 "src_user": "Account"})
    table.insert(0, "#", range(1, len(table) + 1))
    if labelled is not None:
        table["Red team target"] = table["Host"].isin(labelled)
    return table


def accounts_table(order):
    """The accounts whose logons built the tree, for deciding which credentials to reset: those on the paths to
    check first come first, then by how many hosts they reached."""
    g = order.assign(first=order["tier"] <= 2).groupby("src_user")
    table = pd.DataFrame({"Hosts to check first": g["first"].sum().astype(int), "Hosts reached": g.size(),
                          "First used": g["t_reached"].min().map(_when), "Last used": g["t_reached"].max().map(_when)})
    table = table.rename_axis("Account").reset_index()
    table = table.sort_values(["Hosts to check first", "Hosts reached", "First used"],
                              ascending=[False, False, True]).reset_index(drop=True)
    return table if table["Hosts to check first"].any() else table.drop(columns="Hosts to check first")


def _notes(order, hops, beyond, labelled, seed_targets, start=None, reached_all=None):
    notes = ["Reached means a logon arrived from this tree, not that the host is proven compromised."]
    if start is not None and start <= sd.WARM_UP_DAYS * sd.DAY:
        notes.append(f"The data begins on day 1, so before day {sd.WARM_UP_DAYS + 1} an account's \"first logon\" to a "
                     "host may just be its first in the data, not its first ever: it weighs less here, and hop 2 may "
                     "take in more hosts.")
    deepest = int(order["hop"].max())
    if deepest < hops and (order["tier"] == 1).any() and order["open"].any():
        # Hops asks for a column the chart cannot draw yet. The title explains it in the other cases: "none has
        # spread further yet", or ", no further than hop N" once no host reached can pass the spread on.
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


def render_spread(root, seed_type, seed, t_alert, key, flagged="step"):
    """The view for an alert on `seed` at `t_alert`, as known at the dashboard's clock. The alert exists once it is
    scored (sd.raised_at); the tree starts LOOK_BACK_H before the alert; nothing after the clock is used."""
    clock_now = clock.ensure()
    start, raised = sd.start_of(t_alert), sd.raised_at(t_alert)
    if clock_now < raised:
        who = seed if seed_type == "host" else f"account {seed}"
        st.info(f"No alert on {who} yet at {moment(clock_now)}. It will be raised at {moment(raised)}: it flags "
                f"{_flagged(t_alert, flagged)}, and alerts are scored by the {_period()}, so this view has no tree "
                "until then.")
        st.button("Set the clock to the alert", on_click=clock.set_to, args=(raised,), key=f"{key}_goto")
        return
    c0, c1, c2 = st.columns([2, 1, 2])
    show = c0.radio("Show", [LIVE, AT_ALERT], horizontal=True, key=f"{key}_show",
                    help="Live follows the clock, as a dashboard that refreshes itself. The other keeps the moment "
                         "the alert was raised, as a fixed time range in a log search.")
    now = clock_now if show == LIVE else raised
    hops = c1.radio("Hops", HOPS, horizontal=True, key=f"{key}_hops")
    modes = [PRIORITY, EVALUATION] if sd.has_labels(_store(root)) else [PRIORITY]
    mode = c2.radio("Color by", modes, horizontal=True, key=f"{key}_color")
    nodes, beyond, reached_all = _drawn(root, seed_type, seed, start, hops, now)
    if nodes.empty:
        st.info(f"No remote logons from {'host' if seed_type == 'host' else 'account'} {seed} between "
                f"{sd.clock(start)} and {moment(now)}.")
        return

    labelled, seed_targets = _targets(root, seed_type, seed, start, now) if mode == EVALUATION else (None, None)
    fig, title, subtitle = _figure(root, seed_type, seed, start, hops, mode, now)
    st.markdown(heading(title, subtitle), unsafe_allow_html=True)
    # changed in place as the clock moves, so the chart does not flash and what is below it does not jump
    live_chart(fig, key=f"{key}_chart", config=CONFIG)
    order = sd.check_order(nodes, now)
    st.caption(_notes(order, hops, beyond, labelled, seed_targets, start, reached_all))
    hosts, accounts = st.tabs(["Check in this order", "Accounts used"])
    table = check_table(order, seed_type, seed, start, labelled)
    hosts.dataframe(table, hide_index=True, width="stretch", height=min(len(table), 10) * 35 + 38)
    table = accounts_table(order)
    accounts.dataframe(table, hide_index=True, width="stretch", height=min(len(table), 10) * 35 + 38)
    with st.expander("How the tree and the order are built"):
        st.markdown(
            "- **Time:** only logons up to the dashboard's clock are used, as an analyst on shift would have them. "
            f"An alert exists once the detector has scored it, at the end of the {_period()} that holds what it "
            "flags (one step, or an hour from the alert queue). Live follows the clock; the other choice keeps the "
            "moment the alert was raised.\n"
            f"- **Hop 1:** every remote logon from the start host, or by the start account, from {sd.LOOK_BACK_H} h "
            "before the alert: the flagged step is often not the first move, and if the alerted host was itself "
            "reached in a spread, it was reached at most one window (24 h) before.\n"
            "- **Hop 2 and later:** only new edges, an account's first remote logon to that host, within 24 h after "
            "the source host was first reached. A host reached less than 24 h ago can still pass the spread on; "
            "it has a dark ring while such hosts are at most half of the tree (a mark on most hosts singles out "
            "none), and the title counts them. Hops sets how far the tree is drawn.\n"
            "- Each host is reached once, at the earliest time any path that keeps these rules gets there. So the "
            "tree only grows as the clock moves: a host never changes its hop or time. Hosts that share a parent are "
            "stacked in check order, so the tree reads top to bottom like the list; hosts with no spread from them "
            "are a block of dots, one per host, in the same order.\n"
            "- **Order:** hosts the spread went on from, most hosts reached through them first; then the hosts they "
            "reached; then hosts reached by an account's first logon there; then hosts the account had logged on "
            "to before. Within each, the most recently reached first.\n"
            "- **Accounts used:** the account of the logon that reached each host; accounts on the paths to check "
            "first come first.\n"
            "- **Time strip:** how many hosts had been reached at each moment, from the tree's start to the clock: "
            "one step per host, so a steep rise is a burst and a flat line is a lull. The shaded part is the last "
            "24 h, when the hosts reached can still pass the spread on. Each host to check first is a dot on its own "
            "step of the line. Times are relative days of the LANL data, not calendar dates.\n"
            "- **Red team label (evaluation):** red marks hosts the red team had logged on to by then, from any of "
            "its start hosts.")


def render_from_context(ctx, key="v5_ctx"):
    """From a V3 alert: InvestigationContext(entity_type, entity_id, time_seconds)."""
    root = _root_or_stop()
    if root is not None:
        render_spread(root, ctx.entity_type, ctx.entity_id, int(ctx.time_seconds), key, flagged="hour")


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


def render():
    st.header("Spread graph")
    root = _root_or_stop()
    if root is None:
        return
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and st.toggle("Start from the alert selected in the alert queue", value=True, key="v5_use_ctx"):
        st.caption(f"Alert from the alert queue on {'host' if ctx.entity_type == 'host' else 'account'} "
                   f"**{ctx.entity_id}**: it flags {_flagged(int(ctx.time_seconds), 'hour')}.")
        render_from_context(ctx)
        return
    con = _store(root)
    examples = {}
    if sd.has_labels(con):
        for s in sd.red_team_sources(con).itertuples():
            label = f"Red team host {s.seed}, first labelled step {sd.clock(s.t0)} (evaluation)"
            examples[label] = ("host", s.seed, int(s.t0))
    choice = st.selectbox("Start from", [*examples, "Custom"], key="v5_start")
    if choice == "Custom":
        c1, c2, c3, c4 = st.columns([1, 2, 1, 1])
        seed_type = c1.selectbox("Start type", ["host", "user"], key="v5_type",
                                 format_func={"host": "Host", "user": "Account"}.get)
        seed = c2.text_input("Host or account", value="C17693", key="v5_seed").strip()
        day = c3.number_input("Alert day", 1, sd.LAST_DAY, value=2, key="v5_day")
        hour = c4.number_input("Alert hour", 0, 23, value=17, key="v5_hour")
        if not seed:
            st.info("Enter a host or account.")
            return
        t_alert = (int(day) - 1) * sd.DAY + int(hour) * 3600 + 1
    else:
        seed_type, seed, t_alert = examples[choice]
        st.caption("From the red team labels: as if an alert had been raised on this host at its first labelled "
                   "step.")
    render_spread(root, seed_type, seed, t_alert, key="v5_manual", flagged="hour" if choice == "Custom" else "step")
