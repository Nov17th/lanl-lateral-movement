"""Data and layout for V5, the spread graph, and the SOC line V6 shares. No Streamlit here, so the layout can be
tested (soc_words imports the clock's moment() when called).

The tree comes from analysis.spread.spread_tree over <LANL_OUT>/analysis/spread/remote_logon.parquet, which
`python analysis/spread.py --out <out>` builds once.
"""
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from analysis.spread import DAY, LOOK_BACK_H, WINDOW_H, build_tree, open_redteam, open_remote_logon, tree_events
from dashboard import soc_state as soc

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
X_PAD = 0.7  # the tree's x axis runs from -X_PAD to hops + X_PAD, wider only when a block's label needs room


def data_root():
    value = os.environ.get("LANL_OUT")
    return Path(value) if value else None


def remote_logon_path(root):
    return Path(root) / "analysis" / "spread" / "remote_logon.parquet"


def connect(root):
    con = duckdb.connect()
    open_remote_logon(con, remote_logon_path(root))
    open_redteam(con, root)
    return con


def has_labels(con):
    return con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'redteam'").fetchone()[0] > 0


def red_team_steps(con, run=None):
    """Every step of the red team's log; with a SOC replay's run, less those the run blocked: in its world they never
    happened. Few (749 in LANL), so a view reads them once and cuts them at its clock with red_team_targets."""
    steps = con.execute('SELECT time, "user" AS src_user, src_comp, dst_comp FROM redteam').df()
    return steps if run is None else soc.drop_blocked(steps, run)


def red_team_targets(steps, seed_type, seed, start, now):
    """As known at `now`, from red_team_steps: (every destination the red team had logged on to, from any of its
    hosts; those it had logged on to from this seed since `start`)."""
    steps = steps[steps["time"] <= int(now)]
    col = "src_comp" if seed_type == "host" else "src_user"
    from_seed = steps[(steps[col] == seed) & (steps["time"] >= int(start))]
    return set(steps["dst_comp"]), set(from_seed["dst_comp"])


# How often the detector (V3) scores, in seconds: a real-time detector scores each hour as soon as it ends, so an alert
# on a step exists once the hour holding the step is over.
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


def without_blocked(evts, run):
    """The logons of events() less those the SOC's cut-offs blocked (soc_state.drop_blocked), in the same order."""
    if run is None or (run.actions.empty and run.eradicated.empty):
        return evts
    df = pd.DataFrame(evts, columns=[*soc.EVENT_KEY, "is_new", "from_seed"])
    return list(soc.drop_blocked(df, run).itertuples(index=False, name=None))


def tree_at(evts, seed_type, seed, start, now):
    """Nodes reached (hop >= 1) from the logons up to `now`, with the new-edge flag and the number of logons up to
    `now` of the logon group that reached each one."""
    nodes, edges = build_tree(evts, seed_type, seed, int(start), t_end=int(now))
    first = edges.loc[edges["in_tree"], ["dst_comp", "is_new", "n_logon"]].rename(columns={"dst_comp": "host"})
    return nodes[nodes["hop"] > 0].merge(first, on="host", how="left").reset_index(drop=True)


LOCK = "🔒"  # before a name the SOC keeps cut off at the clock


def soc_words(run, now, hosts, accounts, since, without=None, noun="tree", most=3):
    """The SOC's line over a spread at `now`, for V5 (noun 'tree') and V6 ('spread'), as (cut-offs, count).

    Cut-offs: those of the spread's hosts and accounts that held after `since`, where it starts, each name once with
    its latest; those in force first, then the lifted ones, hosts before accounts and the latest first. Count: how
    many hosts the spread would have reached without any cut-off (`without`). That is hindsight, as in the replay's
    world the blocked logons never happened, so only an evaluation passes it; None leaves it out."""
    from dashboard.clock import moment  # imports Streamlit: only when called

    a = soc.actions_as_of(run, now)
    if a.empty:
        return "nothing cut off yet", ""
    on = a[((a["kind"] == soc.ISOLATE_HOST) & a["target"].isin(hosts))
           | ((a["kind"] == soc.RESET_ACCOUNT) & a["target"].isin(accounts))]
    last = (on[on["end_at"] > since].sort_values(["start_at", "end_at"])
            .drop_duplicates(["kind", "target"], keep="last"))
    last = last.assign(is_account=last["kind"] == soc.RESET_ACCOUNT).sort_values(
        ["is_account", "end_at", "target"], ascending=[True, False, True])
    word = {soc.ISOLATE_HOST: "isolated", soc.RESET_ACCOUNT: "reset"}

    def listed(rows, name):
        names = [name(r) for r in rows.itertuples(index=False)]
        return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")

    held, lifted = last[last["state"] == soc.IN_FORCE], last[last["state"] == soc.LIFTED]
    if held.empty and lifted.empty:
        said = f"nothing in this {noun} has been cut off"
    else:
        parts = [f"{word[kind]} now " + listed(rows, lambda r: f"{LOCK} <b>{r.target}</b> until {moment(r.end_at)}")
                 for kind, rows in held.groupby("kind", sort=False)]
        said = "; ".join(parts) or f"nothing in this {noun} is cut off now"
        if len(lifted):
            said += "; earlier, " + listed(lifted, lambda r: f"<b>{r.target}</b> {word[r.kind]} from "
                                                             f"{moment(r.start_at)} to {moment(r.end_at)}")
    if without is None:
        return said, ""
    count = f"{without:,} host{'' if without == 1 else 's'}"
    return said, f"Without the SOC's cut-offs, this {noun} would have reached {count} by now."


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
    middle of its children, and GROUP_GAP rows around every subtree. The root sits on the row of its first child, so
    the alerted host is on the first screen even when the tree is taller than the window.
    A host with more than collapse_over leaf children has them drawn as one block of dots, one per host, BLOCK_COLS
    wide and centred on their column like a host drawn on its own, in sibling order, `pitch` apart, with a bracket on
    its left edge (x_bracket, top to bottom) for the parent's edge to all, and room for a label from x_end.

    Returns (shapes, members): one row per drawn node (kind root, host or block) and one row per dot in a block.
    """
    hops = int(nodes["hop"].max()) if len(nodes) else 1
    dx = DOT_PX * (hops + 2 * X_PAD) / PLOT_PX  # dots DOT_PX apart on the narrowest plot
    dy = DOT_PX / ROW_PX
    parent = {h: (root_label if hop == 1 else src)
              for h, hop, src in nodes[["host", "hop", "src_comp"]].itertuples(index=False)}
    t_of = dict(zip(nodes["host"], nodes["t_reached"]))
    # Given check_order's output (it has a tier), siblings keep its row order, so down each column the hosts come in
    # the check list's order; otherwise they are stacked in the order they were reached.
    hosts = nodes["host"] if "tier" in nodes else nodes.sort_values(["t_reached", "host"])["host"]
    children = {}
    for host in hosts:
        children.setdefault(parent[host], []).append(host)

    shapes, members, y_next = [], [], 0.0

    def place(node, hop):
        nonlocal y_next
        kids = children.get(node, [])
        leaves = [k for k in kids if k not in children]
        grouped = leaves if collapse_over is not None and len(leaves) > collapse_over else []
        ys, last_was_group, first = [], False, None
        for k in kids:
            if k in grouped:
                continue
            group = k in children
            if ys and (group or last_was_group):
                y_next += GROUP_GAP
            ys.append(place(k, hop + 1))
            first = ys[0]
            last_was_group = group
        if grouped:
            rows = -(-len(grouped) // BLOCK_COLS)
            top = y_next + (GROUP_GAP if ys else 0)
            bottom = top + (rows - 1) * dy
            left = hop + 1 - (BLOCK_COLS - 1) * dx / 2
            for i, h in enumerate(grouped):
                members.append({"block": f"block:{node}", "host": h, "x": left + (i % BLOCK_COLS) * dx,
                                "y": top + (i // BLOCK_COLS) * dy})
            center = (top + bottom) / 2
            first = top if first is None else first
            shapes.append({"id": f"block:{node}", "kind": "block", "hop": hop + 1, "parent": node, "y": center,
                           "t": min(t_of[h] for h in grouped), "top": top, "bottom": bottom,
                           "x_bracket": left - 1.6 * dx, "x_end": left + BLOCK_COLS * dx, "pitch": dx})
            ys.append(center)
            y_next = bottom + 1
        if ys and hop == 0:
            y = first
        elif ys:
            y = sum(ys) / len(ys)
        else:
            y = y_next
            y_next += 1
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


def can_spread(nodes, now, isolated=None):
    """Whether each host reached can still pass the spread on at `now`: reached less than WINDOW before, and not
    isolated by the SOC until its window has closed. isolated: {host: when it is back}, for those isolated at `now`."""
    back = nodes["host"].map(isolated or {}).fillna(0)
    return (nodes["t_reached"] > int(now) - WINDOW) & (back < nodes["t_reached"] + WINDOW)


def check_order(nodes, now=None, isolated=None):
    """The hosts in the order to check them, with a tier and a short reason:
    1  a host the spread went on from (a relay), the one with the most hosts reached through it first;
    2  a host reached from a relay, so two or more hops out, those of each relay together in the relays' order;
    3  a host the spread has not gone on from, reached by an account's first logon there (a new edge);
    4  a host the spread has not gone on from, reached by an account that had logged on there before.
    Otherwise the most recently reached comes first. Tier 2 follows its relays, as the tree draws the hosts a relay
    reached together: so the tree reads top to bottom in the list's order (a relay further out, with Hops 3, is
    listed with the other relays, ahead of the hosts reached at its hop). With `now` (the nodes are the tree known
    then), a host reached less than WINDOW before it is `open`: it can still pass the spread on, so tiers 3 and 4
    hold only for now. A host the SOC keeps isolated until its window has closed is not open (can_spread)."""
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
    out["open"] = False if now is None else can_spread(out, now, isolated)
    relays = out[out["tier"] == 1].sort_values(["reached_through", "t_reached"], ascending=False)["host"]
    relay_rank = out["src_comp"].map({h: i for i, h in enumerate(relays)}).fillna(len(relays))
    rank = np.select([out["tier"] == 1, out["tier"] == 2], [-out["reached_through"], relay_rank], 0)
    return (out.assign(_rank=rank).sort_values(["tier", "_rank", "t_reached"], ascending=[True, True, False])
            .drop(columns="_rank").reset_index(drop=True))

