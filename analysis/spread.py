#!/usr/bin/env python3
"""Q4 spread tree: from a suspected host or account and a start time, follow remote logons of people forward in
time and list the hosts reached, hop by hop.

    python analysis/spread.py --out <out> [--memory-limit 14GB] [--seeds seeds.csv] [--hops 2] [--window-h 24]

Rules (chosen from the prototype, see reports/data_check/report_spread.md):
  hop 1    every remote logon from the seed host (or by the seed account) at or after the start time, no end time
  hop 2+   only new edges (the user's first remote logon to that host), within window-h hours after the source
           host was reached
A host joins the tree once, at the first logon that reaches it; that logon gives its source host and user.

Reads   <out>/clean/auth/day=N/*.parquet          clean layer
        <out>/redteam/day=N/*.parquet             labels, only for the default seeds and the summary
Writes  <out>/analysis/spread/remote_logon.parquet  remote LogOn rows with is_new, built once (--rebuild to redo)
        <out>/analysis/spread/nodes.parquet         one row per (tree, host)
        <out>/analysis/spread/edges.parquet         one row per (tree, user, source, destination) followed
        <out>/analysis/spread/summary.csv           one row per tree
Default seeds: each red team source host, from its first labelled step. --seeds takes a CSV with columns
seed_type (host or user), seed, t0 (seconds, as in the data). All outputs are row-level: never commit them.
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
HOPS = 2
WINDOW_H = 24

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


def spread_tree(con, seed_type, seed, t0, hops=HOPS, window_h=WINDOW_H):
    """Build one tree from a view named remote_logon. Returns (nodes, edges) as DataFrames.

    nodes: hop, host, t_reached, day, src_comp and src_user of the logon that reached the host. A host seed is the
           hop 0 row; an account seed has no hop 0 row.
    edges: every (user, source, destination) logon group the rules allowed at each hop, with in_tree marking the one
           that reached the destination first. Other edges are extra paths to hosts already in the tree.
    """
    if seed_type not in ("host", "user"):
        raise ValueError("seed_type must be host or user")
    window = int(window_h * HOUR)
    con.execute("""CREATE OR REPLACE TEMP TABLE sp_nodes
                   (hop INTEGER, host VARCHAR, t_reached BIGINT, src_comp VARCHAR, src_user VARCHAR)""")
    con.execute("""CREATE OR REPLACE TEMP TABLE sp_edges (hop INTEGER, src_user VARCHAR, src_comp VARCHAR,
                   dst_comp VARCHAR, first_time BIGINT, n_logon BIGINT, is_new BOOLEAN)""")
    if seed_type == "host":
        con.execute("INSERT INTO sp_nodes VALUES (0, ?, ?, NULL, NULL)", [seed, int(t0)])
    not_in_tree = "NOT EXISTS (SELECT 1 FROM sp_nodes x WHERE x.host = r.dst_comp)"
    for k in range(1, hops + 1):
        if k == 1:
            col = "src_comp" if seed_type == "host" else "src_user"
            con.execute(f"""CREATE OR REPLACE TEMP TABLE sp_step AS
                SELECT r.time, r.src_user, r.src_comp, r.dst_comp, r.is_new FROM remote_logon r
                WHERE r.{col} = ? AND r.time >= ? AND {not_in_tree}""", [seed, int(t0)])
        else:
            con.execute(f"""CREATE OR REPLACE TEMP TABLE sp_step AS
                SELECT r.time, r.src_user, r.src_comp, r.dst_comp, r.is_new
                FROM remote_logon r JOIN sp_nodes n ON r.src_comp = n.host AND n.hop = {k - 1}
                WHERE r.is_new AND r.time BETWEEN n.t_reached AND n.t_reached + {window} AND {not_in_tree}""")
        # A host joins at its first logon; ties in the same second go to the smallest source host, then user.
        con.execute(f"""INSERT INTO sp_nodes
            SELECT {k}, dst_comp, time, src_comp, src_user FROM sp_step
            QUALIFY row_number() OVER (PARTITION BY dst_comp ORDER BY time, src_comp, src_user) = 1""")
        con.execute(f"""INSERT INTO sp_edges
            SELECT {k}, src_user, src_comp, dst_comp, min(time), count(*), bool_or(is_new)
            FROM sp_step GROUP BY src_user, src_comp, dst_comp""")
    nodes = con.execute(f"""SELECT hop, host, t_reached, (t_reached - 1) // {DAY} + 1 AS day, src_comp, src_user
                            FROM sp_nodes ORDER BY hop, t_reached, host""").df()
    edges = con.execute(f"""SELECT e.hop, e.src_user, e.src_comp, e.dst_comp, e.first_time,
                                   (e.first_time - 1) // {DAY} + 1 AS first_day, e.n_logon, e.is_new,
                                   n.host IS NOT NULL AS in_tree
                            FROM sp_edges e LEFT JOIN sp_nodes n
                              ON n.host = e.dst_comp AND n.src_comp = e.src_comp AND n.src_user = e.src_user
                             AND n.t_reached = e.first_time
                            ORDER BY e.hop, e.first_time, e.dst_comp""").df()
    return nodes, edges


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
    ap.add_argument("--hops", type=int, default=HOPS, help=f"maximum hops (default {HOPS})")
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
        t0 = int(s.t0)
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
               **{f"hop_{k}": int(per_hop.get(k, 0)) for k in range(1, args.hops + 1)}, "edges": len(edges)}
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