#!/usr/bin/env python3
"""Prototype of the Q4 spread tree on the converted Parquet, before the curated layer exists: start from a
suspected host, follow remote logons forward in time hop by hop, and compare the hosts reached with the
red team labels. Several variants (look-back, depth, time window, new edges only) show how much each one
finds and how large the tree gets.

    python lanl_spread_check.py --out OUT --memory-limit 14GB
    python lanl_spread_check.py --out OUT --seed C22409

The seed time is the seed's first labelled red team step, minus the look-back. In the dashboard it will
come from an alert instead. Reads the Parquet folders written by lanl_check.py convert and writes
OUT/report_spread.md and OUT/spread_summary.csv. Row-level files (the remote logon table and one tree per
variant) go to OUT/spread/ and must not be committed.
"""
import argparse
import os

import pandas as pd

from lanl_check import DAY, HUMAN_OK, INFO, PASS, WARN, Report, connect, sql_path

HOUR = 3600

# name, look-back (hours), depth, window after a host is reached (hours), new edges only from hop 2 on
VARIANTS = [
    ("1 hop", 0, 1, None, False),
    ("1 hop, look back 9 h", 9, 1, None, False),
    ("2 hops, 24 h", 9, 2, 24, False),
    ("2 hops, 24 h, new edges", 9, 2, 24, True),
    ("3 hops, 24 h, new edges", 9, 3, 24, True),
]


def pct(x):
    return f"{x:.1%}"


def build_remote_logons(con, out, rebuild):
    """Remote logons of people (HUMAN_OK, LogOn, src_comp <> dst_comp) with a flag for the first logon of
    each user to each host. Written once to OUT/spread/ and reused."""
    folder = os.path.join(out, "spread")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "remote_logons.parquet")
    if rebuild or not os.path.exists(path):
        con.execute(f"""COPY (
            WITH rl AS (SELECT time, src_user AS u, src_comp AS s, dst_comp AS d FROM auth
                        WHERE {HUMAN_OK} AND auth_orient = 'LogOn' AND src_comp <> dst_comp),
                 first AS (SELECT u, d, min(time) AS t_first FROM rl GROUP BY 1, 2)
            SELECT rl.*, rl.time = first.t_first AS is_new FROM rl JOIN first USING (u, d)
        ) TO '{sql_path(path)}' (FORMAT parquet, COMPRESSION zstd)""")
    con.execute(f"CREATE VIEW rl AS SELECT * FROM read_parquet('{sql_path(path)}')")
    return folder


def spread(con, seed, t0, depth, window_h, new_only):
    """Breadth-first spread by hop count. A host reached at hop k is first logged on to, at or after the
    time its source was reached, from a host reached at hop k-1. The seed has no window; other hosts only
    pass the spread on within window_h hours of being reached."""
    con.execute("DROP TABLE IF EXISTS reach")
    con.execute("""CREATE TEMP TABLE reach (host VARCHAR, t BIGINT, hop INTEGER, via_user VARCHAR,
                                            via_host VARCHAR)""")
    con.execute("INSERT INTO reach VALUES (?, ?, 0, NULL, NULL)", [seed, t0])
    win = "" if window_h is None else f"AND (f.hop = 0 OR rl.time <= f.t + {int(window_h * HOUR)})"
    for k in range(1, depth + 1):
        new = "AND rl.is_new" if new_only and k >= 2 else ""
        con.execute(f"""INSERT INTO reach
            SELECT rl.d, min(rl.time), {k}, arg_min(rl.u, rl.time), arg_min(rl.s, rl.time)
            FROM rl JOIN reach f ON rl.s = f.host AND f.hop = {k - 1}
            WHERE rl.time >= f.t {win} {new}
              AND rl.d NOT IN (SELECT host FROM reach)
            GROUP BY rl.d""")


def main():
    ap = argparse.ArgumentParser(description="LANL spread tree prototype (Q4)")
    ap.add_argument("--out", required=True, help="folder written by lanl_check.py convert")
    ap.add_argument("--seed", help="host to start from (default: the red team source host with most events)")
    ap.add_argument("--rebuild", action="store_true", help="rebuild OUT/spread/remote_logons.parquet")
    ap.add_argument("--threads", type=int)
    ap.add_argument("--memory-limit", help="e.g. 14GB")
    a = ap.parse_args()
    a.data_dir = a.out
    con = connect(a)
    rep = Report("LANL spread tree prototype (Q4)")

    for name in ["auth", "redteam"]:
        d = os.path.join(a.out, name)
        if not os.path.isdir(d):
            raise SystemExit(f"{d} not found; run lanl_check.py convert first")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM "
                    f"read_parquet('{sql_path(d)}/*/*.parquet', hive_partitioning=true)")
    folder = build_remote_logons(con, a.out, a.rebuild)

    seed = a.seed or con.execute(
        "SELECT src_comp FROM redteam GROUP BY 1 ORDER BY count(*) DESC LIMIT 1").fetchone()[0]
    t_label = con.execute("SELECT min(time) FROM redteam WHERE src_comp = ?", [seed]).fetchone()[0]
    if t_label is None:
        raise SystemExit(f"{seed} is not a red team source host; pass a seed that is")
    rep.note(f"Seed {seed}; its first labelled step is on day {(t_label - 1) // DAY + 1}, "
             f"hour {((t_label - 1) % DAY) / HOUR:.1f}. Edges are remote logons of people (HUMAN_OK, LogOn).")

    # S1: the tree can only find what its edges contain, so first check that red team steps are among them
    n_rt, n_in = con.execute("""SELECT count(*), count(*) FILTER (WHERE EXISTS (
            SELECT 1 FROM rl WHERE rl.time = r.time AND rl.u = r."user" AND rl.s = r.src_comp AND rl.d = r.dst_comp))
        FROM redteam r""").fetchone()
    rep.add("S1 red team steps among the edges", f"{n_in}/{n_rt} ({pct(n_in / n_rt)})",
            PASS if n_in >= 0.95 * n_rt else WARN,
            "" if n_in >= 0.95 * n_rt else "widen the edge filter (outcome, auth_orient) before trusting recall")
    n_edges = con.execute("SELECT count(*) FROM rl").fetchone()[0]
    rep.add("S1 remote logons of people", f"{n_edges:,}", INFO)

    con.execute("""CREATE TEMP TABLE targets AS
        SELECT dst_comp AS host, min(time) AS t_label, bool_or(src_comp = ?) AS from_seed
        FROM redteam GROUP BY 1""", [seed])
    n_all, n_seed = con.execute("SELECT count(*), count(*) FILTER (WHERE from_seed) FROM targets").fetchone()
    others = [r[0] for r in con.execute(
        "SELECT DISTINCT src_comp FROM redteam WHERE src_comp <> ? ORDER BY 1", [seed]).fetchall()]
    rep.add("S2 labelled target hosts", f"{n_all} in total, {n_seed} reached from {seed} in the labels", INFO)

    rows = []
    for name, back_h, depth, window_h, new_only in VARIANTS:
        t0 = t_label - back_h * HOUR
        spread(con, seed, t0, depth, window_h, new_only)
        con.execute(f"""COPY (SELECT r.*, t.host IS NOT NULL AS labelled FROM reach r
                              LEFT JOIN targets t USING (host) ORDER BY hop, t)
                        TO '{sql_path(os.path.join(folder, f"tree_{len(rows) + 1}.csv"))}' (HEADER)""")
        hops = dict(con.execute("SELECT hop, count(*) FROM reach WHERE hop > 0 GROUP BY 1").fetchall())
        found, found_seed, early = con.execute("""
            SELECT count(*), count(*) FILTER (WHERE t.from_seed), count(*) FILTER (WHERE r.t <= t.t_label)
            FROM reach r JOIN targets t USING (host) WHERE r.hop > 0""").fetchone()
        found_hops = dict(con.execute("""SELECT r.hop, count(*) FROM reach r JOIN targets t USING (host)
                                         WHERE r.hop > 0 GROUP BY 1""").fetchall())
        reached = sum(hops.values())
        hit_src = [r for r in con.execute("SELECT host, hop FROM reach").fetchall() if r[0] in others]
        rows.append({
            "variant": name, "look_back_h": back_h, "hops": depth, "window_h": window_h or "",
            "new_edges_only": new_only, "hosts_reached": reached,
            **{f"hop_{k}": hops.get(k, 0) for k in range(1, 4)},
            **{f"labelled_hop_{k}": found_hops.get(k, 0) for k in range(1, 4)},
            "labelled_found": found, "recall_all": found / n_all, "recall_seed_targets": found_seed / n_seed,
            "found_by_label_time": early, "unlabelled_reached": reached - found,
            "other_sources_reached": ", ".join(f"{h} (hop {k})" for h, k in hit_src) or "none",
        })
        r = rows[-1]
        rep.add(f"S3 {name}",
                f"{reached:,} hosts ({', '.join(f'hop {k}: {v:,}' for k, v in sorted(hops.items()))}); "
                f"labelled targets found {found}/{n_all} ({pct(r['recall_all'])}), "
                f"{found_seed}/{n_seed} of {seed}'s, {early} no later than their label "
                f"(per hop: {', '.join(f'{k}: {v}' for k, v in sorted(found_hops.items()))}); "
                f"outside the labels {reached - found:,}; "
                f"other source hosts reached: {r['other_sources_reached']}", INFO)

    summary = pd.DataFrame(rows)
    summary.to_csv(os.path.join(a.out, "spread_summary.csv"), index=False)
    best = summary.loc[summary["recall_all"].idxmax()]
    rep.add("S4 most labelled targets found",
            f"{best['variant']}: {pct(best['recall_all'])} with {best['hosts_reached']:,} hosts in the tree", INFO,
            "hosts found outside the labels go to the manual review checklist")
    rep.note("The seed time comes from the labels here. In the dashboard it comes from an alert, which usually "
             "fires later, so these recall figures are optimistic.")
    rep.note("Trees per variant: spread/tree_<n>.csv in the --out folder (row-level, do not commit). "
             "Summary: spread_summary.csv.")
    rep.write(os.path.join(a.out, "report_spread.md"))


if __name__ == "__main__":
    main()