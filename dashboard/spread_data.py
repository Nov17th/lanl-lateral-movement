"""Data and layout for V5, the spread graph. No Streamlit here, so the layout can be tested.

The tree comes from analysis.spread.spread_tree over <LANL_OUT>/analysis/spread/remote_logon.parquet, which
`python analysis/spread.py --out <out>` builds once.
"""
import os
from pathlib import Path

import duckdb
import pandas as pd

from analysis.spread import open_remote_logon, spread_tree, sql_path

DAY = 86400
COLLAPSE_OVER = 12  # more leaf children than this under one host are drawn as a block of dots
BLOCK_COLS = 20      # dots per row in a block
DOT_PX, ROW_PX, PLOT_PX = 8, 22, 1000  # dot spacing, row height of the tree and usual plot width, in pixels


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


def red_team_targets(con, seed_type, seed, t0):
    """(every labelled destination, labelled destinations reached from this seed at or after t0)."""
    col = "src_comp" if seed_type == "host" else '"user"'
    all_targets = {r[0] for r in con.execute("SELECT DISTINCT dst_comp FROM redteam").fetchall()}
    seed_targets = {r[0] for r in con.execute(
        f"SELECT DISTINCT dst_comp FROM redteam WHERE {col} = ? AND time >= ?", [seed, int(t0)]).fetchall()}
    return all_targets, seed_targets


def tree(con, seed_type, seed, t0, hops):
    """Nodes reached (hop >= 1), with the new-edge flag of the logon that reached each one."""
    cur = con.cursor()  # own temp tables, so two sessions can build trees at once
    try:
        nodes, edges = spread_tree(cur, seed_type, seed, int(t0), hops)
    finally:
        cur.close()
    first = edges.loc[edges["in_tree"], ["dst_comp", "is_new", "n_logon"]].rename(columns={"dst_comp": "host"})
    return nodes[nodes["hop"] > 0].merge(first, on="host", how="left").reset_index(drop=True)


def clock(seconds):
    """LANL relative seconds -> 'day N hh:mm' (relative day and time, not a calendar date)."""
    s = int(seconds) - 1
    return f"day {s // DAY + 1} {s % DAY // 3600:02d}:{s % 3600 // 60:02d}"


def to_day(seconds):
    """Relative seconds -> fractional relative day (day 1 starts at 1.0)."""
    return (seconds - 1) / DAY + 1


def layout(nodes, root_label, collapse_over=COLLAPSE_OVER):
    """Positions for a left-to-right tree: x = hop, leaves stacked in depth-first order, a parent level with the
    middle of its children. When a host has more than collapse_over leaf children, they are drawn as one block of
    small dots, one dot per host, BLOCK_COLS wide and filled in the order they were reached: the block's size stays
    proportional to the number of hosts. Positions are computed on the whole tree, so they do not move when the
    time slider hides hosts reached later.

    Returns (shapes, members): one row per drawn node (kind root, host or block) and one row per dot in a block.
    """
    hops = int(nodes["hop"].max()) if len(nodes) else 1
    dx = DOT_PX * (hops + 1.4) / PLOT_PX  # x runs from -0.7 to hops + 0.7 over about PLOT_PX pixels
    dy = DOT_PX / ROW_PX
    parent = {h: (root_label if hop == 1 else src)
              for h, hop, src in nodes[["host", "hop", "src_comp"]].itertuples(index=False)}
    t_of = dict(zip(nodes["host"], nodes["t_reached"]))
    children = {}
    for host in nodes.sort_values(["t_reached", "host"])["host"]:
        children.setdefault(parent[host], []).append(host)

    shapes, members, y_next = [], [], [0.0]

    def place(node, hop):
        kids = children.get(node, [])
        leaves = [k for k in kids if k not in children]
        grouped = leaves if collapse_over is not None and len(leaves) > collapse_over else []
        ys = [place(k, hop + 1) for k in kids if k not in grouped]
        if grouped:
            rows = -(-len(grouped) // BLOCK_COLS)
            top = y_next[0] + 0.3
            for i, h in enumerate(grouped):
                members.append({"block": f"block:{node}", "host": h, "x": hop + 1 + (i % BLOCK_COLS) * dx,
                                "y": top + (i // BLOCK_COLS) * dy})
            center = top + (rows - 1) * dy / 2
            shapes.append({"id": f"block:{node}", "kind": "block", "hop": hop + 1, "parent": node, "y": center,
                           "t": t_of[grouped[0]], "top": top, "x_end": hop + 1 + BLOCK_COLS * dx})
            ys.append(center)
            y_next[0] = top + (rows - 1) * dy + 1
        if ys:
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
    flip = shapes["y"].max()  # first reached on top
    shapes["y"] = flip - shapes["y"]
    if "top" in shapes:
        shapes["top"] = flip - shapes["top"]
    members["y"] = flip - members["y"]
    return shapes, members


def frame_times(t_first, t_last, max_frames=60):
    """Replay steps from the first to the last reach time: the shortest of 1, 3, 6, 12, 24 or 48 h that keeps the
    number of steps under max_frames. The last step is t_last itself."""
    for hours in (1, 3, 6, 12, 24, 48):
        step = hours * 3600
        if (t_last - t_first) / step < max_frames:
            break
    return list(range(t_first, t_last, step)) + [t_last]


def as_of(nodes, t):
    return nodes[nodes["t_reached"] <= t]


def cumulative(nodes):
    """Hosts reached so far, per hop, at each reach time (for a step chart)."""
    rows = []
    for hop, part in nodes.sort_values("t_reached").groupby("hop"):
        rows.append(pd.DataFrame({"hop": hop, "t": part["t_reached"].to_numpy(),
                                  "hosts": range(1, len(part) + 1)}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["hop", "t", "hosts"])