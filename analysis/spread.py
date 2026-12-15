#!/usr/bin/env python3
"""Q4 spread tree: from a suspected host or account and a start time, follow remote logons of people forward in
time and list the hosts reached, hop by hop.

    python analysis/spread.py --out <out> [--memory-limit 14GB] [--seeds seeds.csv] [--hops 2] [--window-h 24]
                              [--look-back-h 24]

Rules (each set from the problem, not from the labels; the prototype in checks/lanl_spread_check.py only measured
them against the labels afterwards, reports/data_check/report_spread.md):
  hop 1    every remote logon from the seed host (or by the seed account) at or after the start time, no end time
  hop 2+   only new edges (the user's first remote logon to that host), within window-h hours after the source
           host was first reached
Each host is reached once, at the earliest time any path that keeps these rules gets there (the "foremost" path of a
temporal network, Bui-Xuan, Ferreira and Jarry 2003); that logon gives its source host, user and hop. Logons are
taken in time order, so the tree known at a moment T is exactly the final tree cut at T: a host never moves or
changes its time as later logons arrive, which is what an analyst watching in real time needs.

Reads   <out>/clean/auth/day=N/*.parquet          clean layer
        <out>/redteam/day=N/*.parquet             labels, only for the default seeds and the summary
Writes  <out>/analysis/spread/remote_logon.parquet  remote LogOn rows with is_new, built once (--rebuild to redo)
        <out>/analysis/spread/nodes.parquet         one row per (tree, host)
        <out>/analysis/spread/edges.parquet         one row per (tree, user, source, destination) followed
        <out>/analysis/spread/summary.csv           one row per tree
Default seeds: each red team source host, its tree starting LOOK_BACK_H before its first labelled step. --seeds takes
a CSV with columns seed_type (host or user), seed, t0 (seconds, as in the data), and starts the same look-back before
t0. All outputs are row-level: never commit them.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

DAY = 86400
HOUR = 3600
# A host just reached passes the spread on for one day: one cycle of the network's daily rhythm (Q1), since people
# work by the day. Set before looking at the labels.
WINDOW_H = 24
# Start this long before the alert. The flagged step is rarely the first move from the alerted host (on 6 of its 14
# red team days C17693 logged on elsewhere before the day's first labelled step, lead_check.txt), so the tree looks
# back. How far follows from the window, not from the labels: if the alerted host was itself reached in a spread, it
# was reached at most WINDOW_H before the step it is flagged for, so every move from it that belongs to the same
# spread starts within WINDOW_H before the alert. One parameter, set before looking at the labels.
LOOK_BACK_H = WINDOW_H

# Remote logons of people, flagged when it is the user's first remote logon to that host (a new edge).
# Input: a relation clean_logon with the clean auth columns.
REMOTE_LOGON_SQL = """
WITH remote AS (
    SELECT time, day, src_user, src_comp, dst_comp FROM clean_logon
    WHERE auth_orient = 'LogOn' AND src_comp <> dst_comp),
first AS (
    SELECT src_user, dst_comp, min(time) AS t_first FROM remote GROUP BY src_user, dst_comp)
SELECT r.time, r.day, r.src_user, r.src_comp, r.dst_comp, r.time = f.t_first AS is_new
FROM remote r JOIN first f USING (src_user, dst_comp)
ORDER BY r.src_comp, r.time
"""


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def build_remote_logon(con, out, target):
    """Write the remote logon table once. Sorted by source host so a tree can skip most of the file."""
    auth = sql_path(Path(out) / "clean" / "auth" / "day=*" / "*.parquet")
    con.execute(f"CREATE OR REPLACE VIEW clean_logon AS SELECT * FROM read_parquet('{auth}', hive_partitioning=true)")
    target.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({REMOTE_LOGON_SQL}) TO '{sql_path(target)}' (FORMAT parquet, COMPRESSION zstd)")


def open_remote_logon(con, path):
    con.execute(f"CREATE OR REPLACE VIEW remote_logon AS SELECT * FROM read_parquet('{sql_path(path)}')")


def tree_events(con, seed_type, seed, t0, t_end=None):
    """The logons that can carry a spread from this seed, in the order spread_tree takes them: the seed's remote
    logons and every new edge, from t0 to t_end (or the end of the data), from a view named remote_logon. Cheap to
    keep: there are about 139,000 new edges in all of LANL."""
    if seed_type not in ("host", "user"):
        raise ValueError("seed_type must be host or user")
    col = "src_comp" if seed_type == "host" else "src_user"
    until = "" if t_end is None else f" AND time <= {int(t_end)}"
    return con.execute(f"""
        SELECT time, src_user, src_comp, dst_comp, is_new, {col} = ? AS from_seed FROM remote_logon
        WHERE time >= ?{until} AND ({col} = ? OR is_new)
        ORDER BY time, from_seed DESC, src_comp, src_user, dst_comp""", [seed, int(t0), seed]).fetchall()


def spread_tree(con, seed_type, seed, t0, hops=None, window_h=WINDOW_H, t_end=None):
    """Build one tree from a view named remote_logon. Returns (nodes, edges) as DataFrames; see build_tree."""
    return build_tree(tree_events(con, seed_type, seed, t0, t_end), seed_type, seed, t0, hops, window_h)


def build_tree(events, seed_type, seed, t0, hops=None, window_h=WINDOW_H, t_end=None):
    """One pass over tree_events in time order, up to t_end: a logon passes the spread on if it comes from the seed
    (hop 1), or if it is a new edge from a host already reached, within window_h hours after that host was first
    reached (hop of that host + 1). The first such logon to a host reaches it. hops, if given, stops the spread past
    that hop; the pass is linear in the logons, so the whole tree costs little.

    nodes: hop, host, t_reached, day, src_comp and src_user of the logon that reached the host. A host seed is the
           hop 0 row; an account seed has no hop 0 row.
    edges: every (hop, user, source, destination) group of logons that passed the spread on, with in_tree marking
           the one that reached the destination first. Other groups are later paths to hosts already reached.
    """
    window = int(window_h * HOUR)
    reach = {seed: (int(t0), 0, None, None)} if seed_type == "host" else {}
    groups = {}
    for t, user, src, dst, is_new, from_seed in events:
        if t_end is not None and t > t_end:
            break
        if from_seed:
            hop = 1
        else:
            source = reach.get(src)
            if source is None or source[1] == 0 or not source[0] <= t <= source[0] + window:
                continue
            hop = source[1] + 1
        if (hops is not None and hop > hops) or (seed_type == "host" and dst == seed):
            continue
        group = groups.get((hop, user, src, dst))
        if group is None:
            groups[(hop, user, src, dst)] = [t, 1, bool(is_new)]
        else:
            group[1] += 1
            group[2] = group[2] or bool(is_new)
        if dst not in reach:
            reach[dst] = (t, hop, src, user)
    nodes = pd.DataFrame([(hop, host, t, src, user) for host, (t, hop, src, user) in reach.items()],
                         columns=["hop", "host", "t_reached", "src_comp", "src_user"])
    nodes = nodes.astype({"host": "string", "src_comp": "string", "src_user": "string"})  # same types at any size
    nodes.insert(3, "day", (nodes["t_reached"] - 1) // DAY + 1)
    nodes = nodes.sort_values(["hop", "t_reached", "host"]).reset_index(drop=True)
    edges = pd.DataFrame([(hop, user, src, dst, t, n, new) for (hop, user, src, dst), (t, n, new) in groups.items()],
                         columns=["hop", "src_user", "src_comp", "dst_comp", "first_time", "n_logon", "is_new"])
    edges = edges.astype({"src_user": "string", "src_comp": "string", "dst_comp": "string", "is_new": bool})
    edges.insert(5, "first_day", (edges["first_time"] - 1) // DAY + 1)
    edges["in_tree"] = [reach.get(r.dst_comp) == (r.first_time, r.hop, r.src_comp, r.src_user)
                        for r in edges.itertuples()]
    return nodes, edges.sort_values(["hop", "first_time", "dst_comp"]).reset_index(drop=True)


def read_seeds(con, path):
    if path:
        return pd.read_csv(path, usecols=["seed_type", "seed", "t0"])
    return con.execute("""SELECT 'host' AS seed_type, src_comp AS seed, min(time) AS t0
                          FROM redteam GROUP BY src_comp ORDER BY count(*) DESC""").df()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit; use 14GB on a 16 GB machine")
    ap.add_argument("--seeds", help="CSV with seed_type, seed, t0 (default: the red team source hosts)")
    ap.add_argument("--hops", type=int, default=None, help="stop the spread past this hop (default: no limit)")
    ap.add_argument("--look-back-h", type=float, default=LOOK_BACK_H,
                    help=f"start this many hours before each seed's time (default {LOOK_BACK_H})")
    ap.add_argument("--window-h", type=float, default=WINDOW_H,
                    help=f"hours after a host is reached during which it passes the spread on (default {WINDOW_H})")
    ap.add_argument("--rebuild", action="store_true", help="rebuild remote_logon.parquet")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    folder = out / "analysis" / "spread"
    rl_path = folder / "remote_logon.parquet"

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")

    if args.rebuild or not rl_path.exists():
        if not (out / "clean" / "auth").is_dir():
            sys.exit(f"{out / 'clean' / 'auth'} not found; run pipeline/run_clean_auth.py first")
        t = time.time()
        build_remote_logon(con, out, rl_path)
        print(f"Built {rl_path} [{time.time() - t:.0f}s]")
    open_remote_logon(con, rl_path)
    n_rl, n_new = con.execute("SELECT count(*), count(*) FILTER (WHERE is_new) FROM remote_logon").fetchone()
    print(f"Remote logons of people: {n_rl:,}, of which new edges: {n_new:,}")

    rt = out / "redteam"
    has_rt = rt.is_dir()
    if has_rt:
        con.execute(f"CREATE VIEW redteam AS SELECT * FROM "
                    f"read_parquet('{sql_path(rt / 'day=*' / '*.parquet')}', hive_partitioning=true)")
        n_rt, n_in = con.execute("""SELECT count(*), count(*) FILTER (WHERE EXISTS (
                SELECT 1 FROM remote_logon r WHERE r.time = t.time AND r.src_user = t."user"
                                               AND r.src_comp = t.src_comp AND r.dst_comp = t.dst_comp))
            FROM redteam t""").fetchone()
        print(f"Red team steps found among the remote logons: {n_in}/{n_rt}")
    elif not args.seeds:
        sys.exit(f"{rt} not found; pass --seeds")

    seeds = read_seeds(con, args.seeds)
    labelled = {r[0] for r in con.execute("SELECT DISTINCT dst_comp FROM redteam").fetchall()} if has_rt else set()
    all_nodes, all_edges, rows = [], [], []
    for tree_id, s in enumerate(seeds.itertuples(index=False), start=1):
        t0 = max(1, int(s.t0) - int(args.look_back_h * HOUR))
        nodes, edges = spread_tree(con, s.seed_type, s.seed, t0, args.hops, args.window_h)
        nodes.insert(0, "tree_id", tree_id)
        edges.insert(0, "tree_id", tree_id)
        all_nodes.append(nodes)
        all_edges.append(edges)
        reached = nodes[nodes["hop"] > 0]
        hosts = set(reached["host"])
        per_hop = reached.groupby("hop").size()
        row = {"tree_id": tree_id, "seed_type": s.seed_type, "seed": s.seed, "t0": t0,
               "start_day": (t0 - 1) // DAY + 1, "hosts_reached": len(hosts),
               **{f"hop_{k}": int(v) for k, v in per_hop.items()}, "edges": len(edges)}
        text = (f"tree {tree_id}: {s.seed_type} {s.seed} from day {row['start_day']}, hour {(t0 - 1) % DAY / HOUR:.1f}"
                f" -> {len(hosts)} hosts (" + ", ".join(f"hop {k}: {v}" for k, v in per_hop.items()) + ")")
        if has_rt:
            col = "src_comp" if s.seed_type == "host" else '"user"'
            targets = {r[0] for r in con.execute(
                f"SELECT DISTINCT dst_comp FROM redteam WHERE {col} = ? AND time >= ?", [s.seed, t0]).fetchall()}
            row.update({"seed_targets": len(targets), "seed_targets_found": len(hosts & targets),
                        "outside_labels": len(hosts - labelled)})
            text += (f"; labelled targets of the seed found {row['seed_targets_found']}/{len(targets)}, "
                     f"{row['outside_labels']} hosts outside the labels")
        rows.append(row)
        print(text)

    for name, frames in [("nodes", all_nodes), ("edges", all_edges)]:
        con.register("frame", pd.concat(frames, ignore_index=True))
        con.execute(f"COPY frame TO '{sql_path(folder / f'{name}.parquet')}' (FORMAT parquet)")
    pd.DataFrame(rows).to_csv(folder / "summary.csv", index=False)
    print(f"Wrote nodes.parquet, edges.parquet and summary.csv to {folder}")


if __name__ == "__main__":
    main()
