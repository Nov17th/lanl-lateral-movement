"""Data and layout for V5, the spread graph. No Streamlit here, so the layout can be tested.

The tree comes from analysis.spread.spread_tree over <LANL_OUT>/analysis/spread/remote_logon.parquet, which
`python analysis/spread.py --out <out>` builds once.
"""
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from analysis.spread import LOOK_BACK_H, WINDOW_H, build_tree, open_remote_logon, sql_path, tree_events

DAY = 86400
LAST_DAY = 58        # the LANL data covers relative days 1 to 58
WINDOW = WINDOW_H * 3600  # a reached host passes the spread on only this long after it is reached
COLLAPSE_OVER = 25  # more leaf children than this under one host are drawn as a block of dots
BLOCK_COLS = 20      # dots per row in a block
GROUP_GAP = 0.6      # extra rows around a host's subtree, so each group of children stands apart
# The data begins on day 1, so in its first days an account's "first logon" to a host is often only the first one in
# the data. The team's warm-up for this is days 1 to 3 (V3 scores from day 4, analysis/feature_spec.py EVAL_DAYS).
WARM_UP_DAYS = 3
# Dot spacing and row height of the tree, and the narrowest plot it is drawn for (a 1024 px window), in pixels: dots
# DOT_PX apart there never overlap (a dot is 6 px), so a block reads as one dot per host at any wider size too.
DOT_PX, ROW_PX, PLOT_PX = 8, 22, 580


def data_root():
    value = os.environ.get("LANL_OUT")
    return Path(value) if value else None


def remote_logon_path(root):
    return Path(root) / "analysis" / "spread" / "remote_logon.parquet"


def connect(root):
    con = duckdb.connect()
    open_remote_logon(con, remote_logon_path(root))
    rt = Path(root) / "redteam"
    if rt.is_dir():
        con.execute(f"CREATE VIEW redteam AS SELECT * FROM "
                    f"read_parquet('{sql_path(rt / 'day=*' / '*.parquet')}', hive_partitioning=true)")
    return con


def has_labels(con):
    return con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'redteam'").fetchone()[0] > 0


def red_team_sources(con):
    """Each red team source host with its first labelled step, for the evaluation examples."""
    return con.execute("""SELECT src_comp AS seed, min(time) AS t0 FROM redteam
                          GROUP BY src_comp ORDER BY count(*) DESC""").df()


def red_team_targets(con, seed_type, seed, start, now):
    """As known at `now`: (every destination the red team had logged on to, from any of its hosts; those it had
    logged on to from this seed since `start`)."""
    col = "src_comp" if seed_type == "host" else '"user"'
    all_targets = {r[0] for r in con.execute("SELECT DISTINCT dst_comp FROM redteam WHERE time <= ?",
                                             [int(now)]).fetchall()}
    seed_targets = {r[0] for r in con.execute(
        f"SELECT DISTINCT dst_comp FROM redteam WHERE {col} = ? AND time BETWEEN ? AND ?",
        [seed, int(start), int(now)]).fetchall()}
    return all_targets, seed_targets


# How often the detector (V3) scores, in seconds. An alert on a step exists once the hour holding the step is over:
# a real-time detector scores each hour as soon as it ends, against the past only. That is what V3 needs, but its peer
# rank still compares an hour with the rest of its day (analysis/score_anomalies.py): it has to use past hours only.
ALERT_EVERY = 3600


def raised_at(t_alert):
    """When an alert at t_alert is raised: at the end of the scoring period that holds it."""
    return ((int(t_alert) - 1) // ALERT_EVERY + 1) * ALERT_EVERY


def start_of(t_alert):
    """Where the tree starts: LOOK_BACK_H before the alert, since a spread can begin before the step that is flagged
    (see analysis.spread.LOOK_BACK_H)."""
    return max(1, int(t_alert) - int(LOOK_BACK_H * 3600))


def events(con, seed_type, seed, start):
    """The logons that can carry the spread from this seed, from start to the end of the data. A tree at any moment
    is one pass over them (tree_at), so they are fetched once per alert and the clock can move freely."""
    cur = con.cursor()  # own cursor, so two sessions can fetch at once
    try:
        return tree_events(cur, seed_type, seed, int(start))
    finally:
        cur.close()


def tree_at(evts, seed_type, seed, start, now):
    """Nodes reached (hop >= 1) from the logons up to `now`, with the new-edge flag and the number of logons up to
    `now` of the logon group that reached each one."""
    nodes, edges = build_tree(evts, seed_type, seed, int(start), t_end=int(now))
    first = edges.loc[edges["in_tree"], ["dst_comp", "is_new", "n_logon"]].rename(columns={"dst_comp": "host"})
    return nodes[nodes["hop"] > 0].merge(first, on="host", how="left").reset_index(drop=True)


def clock(seconds):
    """LANL relative seconds -> 'day N hh:mm' (relative day and time, not a calendar date). Second 1 is day 1 00:00,
    so a moment given as 'everything up to second t' reads best as clock(t + 1)."""
    s = int(seconds) - 1
    return f"day {s // DAY + 1} {s % DAY // 3600:02d}:{s % 3600 // 60:02d}"


def to_day(seconds):
    """Relative seconds -> fractional relative day (day 1 starts at 1.0)."""
    return (seconds - 1) / DAY + 1


def layout(nodes, root_label, collapse_over=COLLAPSE_OVER):
    """Positions for a left-to-right tree: x = hop, leaves stacked in depth-first order, a parent level with the
    middle of its children, and GROUP_GAP rows around every subtree so siblings that share a parent sit together.
    The root is the exception: it sits on the row of its first child, so the alerted host, where the tree is read
    from, is on the first screen even when the tree is taller than the window.
    When a host has more than collapse_over leaf children, they are drawn as one block of small dots, one dot per
    host, BLOCK_COLS wide, in the same order as siblings (the check order), so each kind of dot fills one region
    and their shares read as areas: the block's size stays proportional to the number of hosts. A bracket
    on the block's left edge (x_bracket, top to bottom) shows the parent's edge goes to all of them.

    Returns (shapes, members): one row per drawn node (kind root, host or block) and one row per dot in a block.
    """
    hops = int(nodes["hop"].max()) if len(nodes) else 1
    dx = DOT_PX * (hops + 1.4) / PLOT_PX  # x runs from -0.7 to hops + 0.7 over PLOT_PX pixels (see stretch)
    dy = DOT_PX / ROW_PX
    parent = {h: (root_label if hop == 1 else src)
              for h, hop, src in nodes[["host", "hop", "src_comp"]].itertuples(index=False)}
    t_of = dict(zip(nodes["host"], nodes["t_reached"]))
    # Given check_order's output (it has a tier), siblings keep its row order, so the tree reads top to bottom in
    # exactly the order of the check list; otherwise they are stacked in the order they were reached.
    hosts = nodes["host"] if "tier" in nodes else nodes.sort_values(["t_reached", "host"])["host"]
    children = {}
    for host in hosts:
        children.setdefault(parent[host], []).append(host)

    shapes, members, y_next = [], [], [0.0]

    def place(node, hop):
        kids = children.get(node, [])
        leaves = [k for k in kids if k not in children]
        grouped = leaves if collapse_over is not None and len(leaves) > collapse_over else []
        ys, last_was_group, first = [], False, None
        for k in kids:
            if k in grouped:
                continue
            group = k in children
            if ys and (group or last_was_group):
                y_next[0] += GROUP_GAP
            ys.append(place(k, hop + 1))
            first = ys[0]
            last_was_group = group
        if grouped:
            rows = -(-len(grouped) // BLOCK_COLS)
            top = y_next[0] + (GROUP_GAP if ys else 0)
            bottom = top + (rows - 1) * dy
            for i, h in enumerate(grouped):
                members.append({"block": f"block:{node}", "host": h, "x": hop + 1 + (i % BLOCK_COLS) * dx,
                                "y": top + (i // BLOCK_COLS) * dy})
            center = (top + bottom) / 2
            first = top if first is None else first
            shapes.append({"id": f"block:{node}", "kind": "block", "hop": hop + 1, "parent": node, "y": center,
                           "t": min(t_of[h] for h in grouped), "top": top, "bottom": bottom,
                           "x_bracket": hop + 1 - 1.6 * dx,
                           "x_end": hop + 1 + BLOCK_COLS * dx})
            ys.append(center)
            y_next[0] = bottom + 1
        if ys and hop == 0:
            y = first
        elif ys:
            y = sum(ys) / len(ys)
        else:
            y = y_next[0]
            y_next[0] += 1
        shapes.append({"id": node, "kind": "root" if hop == 0 else "host", "hop": hop,
                       "parent": None if hop == 0 else parent[node], "y": y, "t": t_of.get(node)})
        return y

    place(root_label, 0)
    shapes = pd.DataFrame(shapes)
    members = pd.DataFrame(members, columns=["block", "host", "x", "y"])
    low_points = [shapes["y"].max()] + ([shapes["bottom"].max()] if "bottom" in shapes else [])
    flip = max(low_points + ([members["y"].max()] if len(members) else []))  # first reached on top, lowest at 0
    shapes["y"] = flip - shapes["y"]
    for col in ("top", "bottom"):
        if col in shapes:
            shapes[col] = flip - shapes[col]
    members["y"] = flip - members["y"]
    return shapes, members


def check_order(nodes, now=None):
    """The hosts in the order to check them, with a tier and a short reason:
    1  a host the spread went on from (a relay), the one with the most hosts reached through it first;
    2  a host reached from a relay, so two or more hops out;
    3  a host the spread has not gone on from, reached by an account's first logon there (a new edge);
    4  a host the spread has not gone on from, reached by an account that had logged on there before.
    Within tiers 2 to 4 the most recently reached comes first. With `now` (the nodes are the tree known then), a
    host reached less than WINDOW before it is `open`: it can still pass the spread on, so tiers 3 and 4 hold
    only for now."""
    deeper = nodes[nodes["hop"] > 1]
    children = deeper.groupby("src_comp")["host"].apply(list).to_dict()
    through = {}
    for host in nodes.sort_values("hop", ascending=False)["host"]:
        through[host] = sum(1 + through.get(c, 0) for c in children.get(host, []))
    out = nodes.assign(reached_through=nodes["host"].map(through))
    new = out["is_new"].fillna(False).astype(bool)
    out["tier"] = np.select([out["reached_through"] > 0, out["hop"] > 1, new], [1, 2, 3], 4)
    plural = np.where(out["reached_through"] == 1, "", "s")
    out["why"] = np.select(
        [out["tier"] == 1, out["tier"] == 2, out["tier"] == 3],
        ["spread on to " + out["reached_through"].astype(str) + " host" + plural,
         "reached from " + out["src_comp"].astype(str), "first logon by this account here"],
        "account had logged on here before")
    out["open"] = False if now is None else out["t_reached"] > int(now) - WINDOW
    until = out["t_reached"].map(lambda t: clock(t + WINDOW))
    out["why"] = np.where(out["open"], out["why"] + "; can still spread until " + until, out["why"])
    rank = np.where(out["tier"] == 1, -out["reached_through"], 0)
    return (out.assign(_rank=rank).sort_values(["tier", "_rank", "t_reached"], ascending=[True, True, False])
            .drop(columns="_rank").reset_index(drop=True))

