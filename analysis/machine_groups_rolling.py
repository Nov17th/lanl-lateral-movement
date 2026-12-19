#!/usr/bin/env python3
"""Machine groups rebuilt every day from past days only: the maps V6 reads, compared with the fixed 58-day map.

For each day d (2-58) and each window W: a map from days max(1, d-W) .. d-1, with the method and parameters of
analysis/machine_groups.py (resolution, seed, minimum group, broad-account quantile). The server list is rebuilt
from the same window with dim_host's rule (>= 20 accounts log on from another host), so nothing from day d or
later is used. A second variant keeps dim_host's 58-day server list, to separate the two sources of look-ahead.
V6 reads the "past 14 d, window servers" maps (dashboard/group_data.py).
  1. build every map and measure how it changes from one day to the next (no labels)
  2. only after the maps are written, the labels: the walk of machine_groups.py, each event on its own day's map

    python -I analysis/machine_groups_rolling.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite

Reads   <LANL_OUT>/curated/edge_day, <LANL_OUT>/curated/dim_host.parquet, <LANL_OUT>/redteam,
        <data>/curated/tv6/b4/{host_group.parquet,b4_summary.json}  (the fixed maps and their parameters)
Writes  <data>/curated/tv6/b4_rolling/host_group_by_day.parquet    one row per (map, day, host seen in the window)
        <data>/curated/tv6/b4_rolling/b4_rolling_summary.json      parameters and the evaluation numbers V6 quotes
        reports/tv6/machine_groups_rolling/: report.md, maps.csv, drift.csv, eval.csv, eval_by_stage.csv,
        eval_by_period.csv, eval_common.csv, host_switches.csv, checks.json, manifest.json
The host table names hosts, so it stays in the data folder; the reports hold counts only. curated/tv6/b4 is
only read.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import networkx as nx
import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis.machine_groups import (SQL, ari, build_graph, communities, label_hosts, md_table,  # noqa: E402
                                     q, sha256)

FIRST_DAY, LAST_DAY = 2, 58      # day 1 has no past
SERVER_MIN_USERS = 20            # dim_host's rule (pipeline/curated/05_dim_host.sql)
STAGES = ([0, 1, 3, 10, 10_000], ["1", "2-3", "4-10", "> 10"])
PCT = ".1%"


def server_sql(source: str, dim_host: str) -> str:
    """The server list for one map: from the window (dim_host's rule on edge_day) or dim_host's 58-day list."""
    if source == "window":
        return f"""SELECT dst_comp AS host FROM edge_day WHERE NOT is_local
                   GROUP BY dst_comp HAVING count(DISTINCT src_user) >= {SERVER_MIN_USERS}"""
    return f"SELECT host FROM read_parquet('{dim_host}') WHERE role = 'server'"


def periods(windows: list[int]) -> list[tuple[int, int, list[int]]]:
    """Event days split where a window stops holding every earlier day: a W-day map of day d uses days
    max(1, d-W)..d-1, which is all of days 1..d-1 while d <= W + 1. Returns (first day, last day, the windows that
    hold every earlier day on all days of the period)."""
    cuts = sorted({w + 1 for w in windows if w + 1 < LAST_DAY})
    edges = [FIRST_DAY - 1] + cuts + [LAST_DAY]
    return [(lo + 1, hi, [w for w in sorted(set(windows)) if hi <= w + 1]) for lo, hi in zip(edges, edges[1:])]


def window_map(con, edge_glob: str, dim_host: str, hosts: pd.DataFrame, days: tuple[int, int], servers: str,
               p: dict) -> tuple[pd.DataFrame, dict]:
    """One map over `days`: hosts (host, kind, group_id, group_size) and label-free stats."""
    con.execute(f"""CREATE OR REPLACE VIEW edge_day AS
        SELECT * FROM read_parquet('{edge_glob}', hive_partitioning = true)
        WHERE day BETWEEN {days[0]} AND {days[1]}""")
    con.execute("CREATE OR REPLACE TEMP TABLE server_hosts AS " + server_sql(servers, dim_host))
    server_set = {r[0] for r in con.execute("SELECT host FROM server_hosts").fetchall()}
    g, _, cap, n_pairs = build_graph(con, edge_glob, days, p["cap_quantile"])
    comm = communities(g, p["resolution"], p["seed"])
    comm_b = communities(g, p["resolution"], p["seed"] + 1)
    roles = hosts[["host"]].assign(role=np.where(hosts["host"].isin(server_set), "server", "other"))
    lab = label_hosts(roles, comm, p["min_group"])
    sizes = lab.loc[lab["kind"] == "group"].groupby("group_id").size()
    stats = {"hosts_in_graph": g.number_of_nodes(), "pairs": n_pairs, "cap": cap, "servers": len(server_set),
             "groups": int(len(sizes)), "hosts_in_groups": int(sizes.sum()),
             "largest_group": int(sizes.max()) if len(sizes) else 0,
             "seed_ari": round(ari(comm, comm_b), 3)}
    return lab[lab["kind"] != "no_logons"].reset_index(drop=True), {"comm": comm, **stats}


def moved(prev: pd.DataFrame, cur: pd.DataFrame) -> tuple[pd.Series, int]:
    """Hosts in a group on both days: match yesterday's groups to today's by shared hosts (one-to-one, most
    shared hosts), then a host moved when today's group is not the match of yesterday's. Returns (moved flag
    per host, hosts compared)."""
    a = prev.loc[prev["kind"] == "group", ["host", "group_id"]].set_index("host")["group_id"]
    b = cur.loc[cur["kind"] == "group", ["host", "group_id"]].set_index("host")["group_id"]
    both = a.index.intersection(b.index)
    if not len(both):
        return pd.Series(dtype=bool), 0
    ct = pd.crosstab(a[both], b[both])
    rows, cols = linear_sum_assignment(-ct.to_numpy())
    match = {ct.index[r]: ct.columns[c] for r, c in zip(rows, cols) if ct.iat[r, c] > 0}
    flag = pd.Series([match.get(a[h]) != b[h] for h in both], index=both)
    return flag, len(both)


class DayMap:
    """Lookups for one map: kind and group per host, group sizes, hosts in groups."""

    def __init__(self, hg: pd.DataFrame):
        self.kind = dict(zip(hg["host"], hg["kind"]))
        self.gid = dict(zip(hg["host"], hg["group_id"]))
        self.gsize = hg[hg["kind"] == "group"].groupby("group_id").size().to_dict()
        self.n_grouped = int(sum(self.gsize.values()))


def walk(rt: pd.DataFrame, map_of_day, reset_daily: bool) -> pd.DataFrame:
    """machine_groups.evaluate, with the map chosen per event (map_of_day(day) -> DayMap). Touched groups are
    the groups, on the event's map, of the hosts touched so far, so a fixed map gives the same numbers as
    machine_groups.py. One row per new target with some history: its kind on that map, and for grouped
    targets the hit and the random baseline."""
    touched_hosts: set[str] = set()
    targeted: set[str] = set()
    rows, day_prev = [], None
    for i, ev in enumerate(rt.itertuples(index=False)):
        if reset_daily and ev.day != day_prev:
            touched_hosts, targeted = set(), set()
        day_prev = ev.day
        m = map_of_day(int(ev.day))
        d = ev.dst_comp
        if d not in targeted and touched_hosts:
            kind = m.kind.get(d, "no_logons")
            row = {"event": i, "day": int(ev.day), "target_kind": kind}
            if kind == "group":
                groups = {m.gid[h] for h in touched_hosts if m.kind.get(h) == "group"}
                cost = sum(m.gsize[g] for g in groups)
                row.update({"hit_group": m.gid[d] in groups, "baseline": cost / m.n_grouped,
                            "hosts_in_touched_groups": cost, "touched_groups": len(groups)})
            rows.append(row)
        touched_hosts.update((ev.src_comp, d))
        targeted.add(d)
    return pd.DataFrame(rows)


def summarise(det: pd.DataFrame, name: str, history: str) -> dict:
    g = det[det["target_kind"] == "group"]
    hit, base = float(g["hit_group"].mean()), float(g["baseline"].mean())
    return {"map": name, "history": history, "new_targets": int(len(det)), "in_a_group": int(len(g)),
            "share_in_a_group": round(len(g) / len(det), 4), "hit_rate": round(hit, 4),
            "random": round(base, 4), "lift": round(hit / base, 2),
            "median_hosts_in_touched_groups": float(g["hosts_in_touched_groups"].median())}


def write_report(path: Path, manifest: dict, checks: list, maps: pd.DataFrame, drift_sum: pd.DataFrame,
                 switches: pd.DataFrame, evals: pd.DataFrame, common: pd.DataFrame, stage: pd.DataFrame,
                 period: pd.DataFrame, when_text: str, p: dict) -> None:
    lines = [
        "# Machine groups rebuilt daily from past days", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s). "
        "Do not edit by hand; rerun the script.", "",
        f"Each map for day d uses only days max(1, d - W) to d - 1, with the fixed map's parameters (resolution "
        f"{p['resolution']:g}, seed {p['seed']}, groups of >= {p['min_group']} hosts, broad accounts above the "
        f"{p['cap_quantile']:g} quantile of the window). \"window servers\": the server list is rebuilt from the "
        f"window with dim_host's rule (>= {SERVER_MIN_USERS} accounts log on from another host), so the map uses "
        "nothing from day d on. \"58-day servers\" keeps dim_host's list, which is built from all 58 days. V6 reads "
        "the \"past 14 d, window servers\" maps, each day's map from 00:00 of that day.", "",
        "## Checks", "", md_table(pd.DataFrame(checks), {"id": "ID", "check": "Check", "status": "Status",
                                                          "value": "Value", "expect": "Expected"}), "",
        "## Maps (no labels)", "",
        "Medians over the days with a full window (day > W).", "",
        md_table(maps, {"map": "Map", "days": "Days", "groups": "Groups", "hosts_in_groups": "Hosts in groups",
                        "largest_group": "Largest group", "days_over_500": "Days with a group > 500",
                        "servers": "Servers", "cap": "Broad-account cap", "seed_ari": "Seed ARI (same day)"},
                 {"groups": ".0f", "hosts_in_groups": ",.0f", "largest_group": ".0f", "servers": ".0f",
                  "cap": ".0f", "seed_ari": ".3f"}), "",
        "## Drift from one day to the next (no labels)", "",
        "ARI over hosts in both maps (communities of any size). Seed ARI is the same day's graph run with another "
        "seed: the change the algorithm alone makes. Moved: hosts in a group on both days whose group is not the "
        "best match of yesterday's group. A move can be a real change of users or a group that split or merged.", "",
        md_table(drift_sum, {"map": "Map", "pairs": "Day pairs", "ari_next_day": "ARI, next day",
                             "seed_ari": "Seed ARI", "share_moved": "Moved per day", "entered": "Hosts entering",
                             "left": "Hosts leaving", "ari_vs_fixed": "ARI vs days 1-58 map"},
                 {"ari_next_day": ".3f", "seed_ari": ".3f", "share_moved": PCT, "entered": ",.0f", "left": ",.0f",
                  "ari_vs_fixed": ".3f"}), "",
        "Hosts in a group on every full-window day, by how often they moved:", "",
        md_table(switches, {"map": "Map", "hosts": "Hosts", "never": "Never", "once": "Once",
                            "two_to_three": "2-3 times", "four_plus": "4+ times"},
                 {"never": PCT, "once": PCT, "two_to_three": PCT, "four_plus": PCT}), "",
        "## Red team: is the next new target in a group the attacker already touched?", "",
        "Labels read only after every map was written. Each event uses its own day's map. New targets: targets "
        "never targeted before, with some history. In a group: the target is in a group on that map; the hit rate "
        "is over these. Random: the share of grouped hosts the touched groups hold, i.e. isolating as many hosts "
        "at random.", "",
        when_text, "",
        md_table(evals, {"map": "Map", "history": "History", "new_targets": "New targets",
                         "in_a_group": "In a group", "share_in_a_group": "Share", "hit_rate": "Hit rate",
                         "random": "Random", "lift": "Lift",
                         "median_hosts_in_touched_groups": "Median hosts in touched groups"},
                 {"share_in_a_group": PCT, "hit_rate": PCT, "random": PCT,
                  "median_hosts_in_touched_groups": ",.0f"}), "",
        "### The same events on every map", "",
        "Only the new targets that are in a group on all the maps below, so the maps are compared on one set.", "",
        md_table(common, {"map": "Map", "history": "History", "events": "Events", "hit_rate": "Hit rate",
                          "random": "Random", "lift": "Lift"}, {"hit_rate": PCT, "random": PCT}), "",
        "### Same day, by number of groups touched", "",
        md_table(stage, {"map": "Map", "groups_touched": "Groups touched", "new_targets": "Grouped targets",
                         "hit_rate": "Hit rate", "random": "Random", "lift": "Lift",
                         "median_hosts_in_touched_groups": "Median hosts in touched groups"},
                 {"hit_rate": PCT, "random": PCT, "median_hosts_in_touched_groups": ",.0f"}), "",
        "### By the day of the event", "",
        "The maps above, split by when the event falls. \"Window = all earlier days\": on these days the map's "
        "window still holds every earlier day. The 58-day server variants are in eval_by_period.csv.", "",
        md_table(period, {"history": "History", "days": "Event days", "map": "Map",
                          "window_is_all_earlier_days": "Window = all earlier days", "new_targets": "New targets",
                          "in_a_group": "In a group", "hit_rate": "Hit rate", "random": "Random", "lift": "Lift"},
                 {"hit_rate": PCT, "random": PCT}), "",
        "Labels are incomplete, so a miss may still be an attacked host.",
    ]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lanl-out", default=os.environ.get("LANL_OUT"), help="folder holding curated/ and redteam/")
    ap.add_argument("--data", required=True, help="data root; the fixed maps are in <data>/curated/tv6/b4")
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "machine_groups_rolling"))
    ap.add_argument("--windows", default="7,14", help="window lengths in days")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")

    t_start = time.time()
    lanl, data, rep = Path(args.lanl_out), Path(args.data), Path(args.reports)
    fixed_dir = data / "curated" / "tv6" / "b4"
    out_dir, tmp_dir = data / "curated" / "tv6" / "b4_rolling", data / "curated" / "tv6" / "b4_rolling.__tmp__"
    if out_dir.exists() and not args.overwrite:
        sys.exit(f"{out_dir} exists; pass --overwrite to replace it")
    windows = [int(x) for x in args.windows.split(",")]
    fixed_summary = json.loads((fixed_dir / "b4_summary.json").read_text())
    p = {k: fixed_summary["params"][k] for k in ("resolution", "seed", "min_group", "cap_quantile")}
    fixed = pd.read_parquet(fixed_dir / "host_group.parquet")
    edge_glob = q(lanl / "curated" / "edge_day" / "day=*" / "*.parquet")
    dim_host = q(lanl / "curated" / "dim_host.parquet")
    checks: list[dict] = []

    def check(cid: str, name: str, ok: bool, value, expect) -> None:
        checks.append({"id": cid, "check": name, "status": "PASS" if ok else "FAIL", "value": value, "expect": expect})
        print(f"{cid} {'PASS' if ok else 'FAIL'}: {name}: {value} (expect {expect})")

    con = duckdb.connect()
    con.execute(f"SET threads = {args.threads}")
    hosts = con.execute(f"SELECT host FROM read_parquet('{dim_host}') ORDER BY host").df()

    # ---- the method rebuilds the fixed map, and the window server rule rebuilds dim_host's servers ---------
    lab, st = window_map(con, edge_glob, dim_host, hosts, (1, 58), "dim_host", p)
    same = fixed[["host", "kind", "group_id"]].merge(lab[["host", "kind", "group_id"]], on="host", how="left",
                                                      suffixes=("", "_new"))
    same["kind_new"] = same["kind_new"].fillna("no_logons")
    n_diff = int(((same["kind"] != same["kind_new"]) |
                  (same["group_id"].fillna("") != same["group_id_new"].fillna(""))).sum())
    check("R1", "days 1-58 with dim_host servers rebuild the fixed map", n_diff == 0, f"{n_diff} hosts differ", 0)
    fixed_comm = st["comm"]
    con.execute(f"""CREATE OR REPLACE VIEW edge_day AS
        SELECT * FROM read_parquet('{edge_glob}', hive_partitioning = true)""")
    win_srv = {r[0] for r in con.execute(server_sql("window", dim_host)).fetchall()}
    dim_srv = {r[0] for r in con.execute(server_sql("dim_host", dim_host)).fetchall()}
    check("R2", "the window server rule on days 1-58 gives dim_host's servers", win_srv == dim_srv,
          f"{len(win_srv)} vs {len(dim_srv)}, {len(win_srv ^ dim_srv)} differ", "identical")

    # ---- every map, past days only ------------------------------------------------------------------------
    configs = [(f"past {w} d, window servers", w, "window") for w in windows] + \
              [(f"past {w} d, 58-day servers", w, "dim_host") for w in windows]
    frames, stats = [], []
    for name, w, servers in configs:
        for d in range(FIRST_DAY, LAST_DAY + 1):
            days = (max(1, d - w), d - 1)
            lab, st = window_map(con, edge_glob, dim_host, hosts, days, servers, p)
            comm = st.pop("comm")
            frames.append(lab.assign(map=name, day=d, window_first=days[0], window_last=days[1]))
            stats.append({"map": name, "window": w, "servers_from": servers, "day": d, "window_first": days[0],
                          "window_last": days[1], "full_window": d - w >= 1,
                          "ari_vs_fixed": round(ari(fixed_comm, comm), 3), **st,
                          "_comm": comm})
        print(f"{name}: {LAST_DAY - FIRST_DAY + 1} maps, {time.time() - t_start:.0f}s")
    hgd = pd.concat(frames, ignore_index=True)
    check("R3", "every map uses only days before its own day", bool((hgd["window_last"] < hgd["day"]).all()),
          f"latest day used = day - {int((hgd['day'] - hgd['window_last']).min())}", "day - 1 or earlier")
    lab_key = {k: g for k, g in hgd.groupby(["map", "day"])}
    ws = sorted(set(windows))
    if len(ws) > 1:
        cols = ["host", "kind", "group_id"]
        same_days = range(FIRST_DAY, ws[0] + 2)
        map_pairs = [(a, b) for a, wa, sa in configs for b, wb, sb in configs if sa == sb and wa == ws[0] != wb]
        n_diff = sum(not lab_key[(a, d)][cols].sort_values("host", ignore_index=True)
                     .equals(lab_key[(b, d)][cols].sort_values("host", ignore_index=True))
                     for a, b in map_pairs for d in same_days)
        check("R5", f"days {FIRST_DAY}-{ws[0] + 1}: every window holds all earlier days, so the maps are the same",
              n_diff == 0, f"{n_diff} of {len(map_pairs) * len(same_days)} day maps differ", 0)

    # ---- drift (no labels) --------------------------------------------------------------------------------
    st_df = pd.DataFrame(stats)
    by_key = {(r["map"], r["day"]): r for r in stats}
    drift, moves = [], []
    for name, _, _ in configs:
        for d in range(FIRST_DAY + 1, LAST_DAY + 1):
            prev, cur = lab_key[(name, d - 1)], lab_key[(name, d)]
            flag, n_both = moved(prev, cur)
            gp = set(prev.loc[prev["kind"] == "group", "host"])
            gc = set(cur.loc[cur["kind"] == "group", "host"])
            drift.append({"map": name, "day": d, "full_window": bool(by_key[(name, d - 1)]["full_window"]),
                          "ari_next_day": round(ari(by_key[(name, d - 1)]["_comm"], by_key[(name, d)]["_comm"]), 3),
                          "seed_ari": by_key[(name, d)]["seed_ari"], "hosts_compared": n_both,
                          "moved": int(flag.sum()), "share_moved": round(float(flag.mean()), 4) if n_both else None,
                          "entered": len(gc - gp), "left": len(gp - gc)})
            if by_key[(name, d - 1)]["full_window"]:
                moves.append(flag.rename("moved").reset_index().rename(columns={"index": "host"})
                             .assign(map=name, day=d))
    drift_df = pd.DataFrame(drift)
    full = drift_df[drift_df["full_window"]]
    drift_sum = (full.groupby("map", sort=False)
                 .agg(pairs=("day", "size"), ari_next_day=("ari_next_day", "median"), seed_ari=("seed_ari", "median"),
                      share_moved=("share_moved", "median"), entered=("entered", "median"), left=("left", "median"))
                 .join(st_df[st_df["full_window"]].groupby("map")["ari_vs_fixed"].median()).reset_index())
    mv = pd.concat(moves, ignore_index=True)
    sw_rows = []
    for name, g in mv.groupby("map", sort=False):
        n_days = g["day"].nunique()
        per_host = g.groupby("host").agg(days=("day", "nunique"), moves=("moved", "sum"))
        steady = per_host[per_host["days"] == n_days]["moves"]
        sw_rows.append({"map": name, "hosts": int(len(steady)), "never": round(float((steady == 0).mean()), 4),
                        "once": round(float((steady == 1).mean()), 4),
                        "two_to_three": round(float(steady.between(2, 3).mean()), 4),
                        "four_plus": round(float((steady >= 4).mean()), 4)})
    switches = pd.DataFrame(sw_rows)
    fw = st_df[st_df["full_window"]]
    maps = (fw.groupby("map", sort=False)
            .agg(days=("day", "size"), groups=("groups", "median"), hosts_in_groups=("hosts_in_groups", "median"),
                 largest_group=("largest_group", "median"), servers=("servers", "median"), cap=("cap", "median"),
                 seed_ari=("seed_ari", "median"))
            .join(st_df.groupby("map")["largest_group"].apply(lambda s: int((s > 500).sum())).rename("days_over_500"))
            .reset_index())

    # ---- write the maps (before any label is read) --------------------------------------------------------
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)
    hgd["group_size"] = hgd["group_size"].astype("Int64")
    hgd.to_parquet(tmp_dir / "host_group_by_day.parquet", index=False, compression="zstd")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.move(str(tmp_dir), str(out_dir))

    # ---- labels: only from here on ------------------------------------------------------------------------
    rt = con.execute(f"""SELECT DISTINCT time, "user" AS user_id, src_comp, dst_comp,
                                CAST(FLOOR((time - 1) / 86400) + 1 AS INTEGER) AS day
                         FROM read_parquet('{q(lanl / 'redteam' / 'day=*' / '*.parquet')}', hive_partitioning = true)
                         ORDER BY time, user_id, src_comp, dst_comp""").df()
    fixed_maps = {
        "days 1-58 (fixed, V6)": DayMap(fixed[["host", "kind", "group_id"]]),
        "days 31-58 (fixed)": DayMap(fixed[["host", "kind_q31_58", "group_id_q31_58"]]
                                     .rename(columns={"kind_q31_58": "kind", "group_id_q31_58": "group_id"})),
    }
    day_maps = {k: DayMap(g) for k, g in lab_key.items()}
    walkers = {n: (lambda d, m=m: m) for n, m in fixed_maps.items()}
    walkers.update({n: (lambda d, n=n: day_maps[(n, d)]) for n, _, _ in configs})
    evals, details = [], {}
    for name, fn in walkers.items():
        for reset, history in ((False, "all earlier days"), (True, "same day")):
            det = walk(rt, fn, reset)
            details[(name, history)] = det
            evals.append(summarise(det, name, history))
    eval_df = pd.DataFrame(evals)
    ref = pd.read_csv(REPO / "reports" / "tv6" / "machine_groups" / "eval.csv")
    ref = ref.assign(map=ref["map"].map({"days 1-58": "days 1-58 (fixed, V6)", "days 31-58": "days 31-58 (fixed)"}))
    cmp_ = eval_df.merge(ref, on=["map", "history"], suffixes=("", "_ref"))
    ok = (len(cmp_) == 4 and (cmp_["in_a_group"] == cmp_["new_targets_in_groups"]).all()
          and np.allclose(cmp_["hit_rate"], cmp_["hit_rate_ref"]) and np.allclose(cmp_["random"], cmp_["mean_baseline"]))
    check("R4", "the walk on the fixed maps gives machine_groups.py's numbers", bool(ok),
          "; ".join(f"{r.map} / {r.history}: {r.in_a_group} {r.hit_rate:.4f} {r.random:.4f}" for r in cmp_.itertuples()),
          "reports/tv6/machine_groups/eval.csv")

    common_rows = []
    headline = ["days 1-58 (fixed, V6)", "days 31-58 (fixed)"] + [n for n, _, s in configs if s == "window"]
    for history in ("all earlier days", "same day"):
        sets = [set(details[(n, history)].query("target_kind == 'group'")["event"]) for n in headline]
        keep = set.intersection(*sets)
        for n in headline:
            g = details[(n, history)].query("target_kind == 'group'")
            g = g[g["event"].isin(keep)]
            hit, base = float(g["hit_group"].mean()), float(g["baseline"].mean())
            common_rows.append({"map": n, "history": history, "events": int(len(g)), "hit_rate": round(hit, 4),
                                "random": round(base, 4), "lift": round(hit / base, 2)})
    common = pd.DataFrame(common_rows)

    stage_rows = []
    for (name, history), det in details.items():
        if history != "same day":
            continue
        g = det[det["target_kind"] == "group"].copy()
        g["groups_touched"] = pd.cut(g["touched_groups"], STAGES[0], labels=STAGES[1])
        for stage, s in g.groupby("groups_touched", observed=True):
            stage_rows.append({"map": name, "groups_touched": str(stage), "new_targets": int(len(s)),
                               "hit_rate": round(float(s["hit_group"].mean()), 4),
                               "random": round(float(s["baseline"].mean()), 4),
                               "lift": round(float(s["hit_group"].mean() / s["baseline"].mean()), 2),
                               "median_hosts_in_touched_groups": float(s["hosts_in_touched_groups"].median())})
    stage = pd.DataFrame(stage_rows)

    # the red team's timing against the windows: a W-day map is the map of all earlier days while day <= W + 1
    win_of = {n: w for n, w, _ in configs}
    per = periods(windows)
    period_rows = []
    for history in ("all earlier days", "same day"):
        for lo, hi, hold in per:
            for name in walkers:
                det = details[(name, history)]
                s = det[det["day"].between(lo, hi)]
                g = s[s["target_kind"] == "group"]
                if not len(g):
                    continue
                hit, base = float(g["hit_group"].mean()), float(g["baseline"].mean())
                period_rows.append({
                    "history": history, "days": f"{lo}-{hi}", "map": name,
                    "window_is_all_earlier_days": ("fixed map" if name not in win_of
                                                   else "yes" if win_of[name] in hold else "no"),
                    "new_targets": int(len(s)), "in_a_group": int(len(g)), "hit_rate": round(hit, 4),
                    "random": round(base, 4), "lift": round(hit / base, 2)})
    period = pd.DataFrame(period_rows)
    n_ev = len(rt)
    ev_per = [(lo, hi, hold, int(rt["day"].between(lo, hi).sum())) for lo, hi, hold in per]
    longest = sum(n for _, _, hold, n in ev_per if ws[-1] in hold) / n_ev
    when_text = (
        f"When the red team acts: {n_ev:,} events, from day {int(rt['day'].min())} to day {int(rt['day'].max())}; "
        + "; ".join(f"days {lo}-{hi}: {n:,} ({n / n_ev:.0%})" for lo, hi, _, n in ev_per) + ". "
        f"A map of the past W days, for day d, is the map of all earlier days as long as d <= W + 1. So the past "
        f"{ws[-1]} d map is the map of all earlier days for {longest:.0%} of the events"
        + (f", the {' and '.join(str(w) for w in ws)} d maps are the same map up to day {ws[0] + 1} (R5), and on the "
           f"red team the window lengths differ only from day {ws[0] + 2} on" if len(ws) > 1 else "")
        + f". The label-free tables above use full windows only (from day {ws[0] + 1}"
        + (f" or {ws[-1] + 1}" if len(ws) > 1 else "") + " on), so they describe mostly other days than these.")

    # ---- reports (counts only) ----------------------------------------------------------------------------
    checks.sort(key=lambda c: c["id"])
    rep.mkdir(parents=True, exist_ok=True)
    st_df.drop(columns=["_comm"]).to_csv(rep / "maps.csv", index=False)
    drift_df.to_csv(rep / "drift.csv", index=False)
    switches.to_csv(rep / "host_switches.csv", index=False)
    eval_df.to_csv(rep / "eval.csv", index=False)
    common.to_csv(rep / "eval_common.csv", index=False)
    stage.to_csv(rep / "eval_by_stage.csv", index=False)
    period.to_csv(rep / "eval_by_period.csv", index=False)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))
    # the numbers V6 quotes, next to the maps it reads (counts only; written after the labels, as b4_summary.json)
    (out_dir / "b4_rolling_summary.json").write_text(json.dumps({
        "script": "analysis/machine_groups_rolling.py", "params": {**p, "windows": windows},
        "checks": {c["id"]: c["status"] for c in checks},
        "evaluation": eval_df.to_dict("records"),
        "evaluation_by_groups_touched": stage.to_dict("records")}, indent=1, default=str))
    manifest = {
        "script": "analysis/machine_groups_rolling.py",
        "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "duckdb": duckdb.__version__, "pandas": pd.__version__,
                     "networkx": nx.__version__},
        "params": {**p, "windows": windows, "server_min_users": SERVER_MIN_USERS, "days": [FIRST_DAY, LAST_DAY]},
        "inputs": {"edge_day": edge_glob, "dim_host.parquet": sha256(lanl / "curated" / "dim_host.parquet"),
                   "b4/host_group.parquet": sha256(fixed_dir / "host_group.parquet"),
                   "b4/b4_summary.json": sha256(fixed_dir / "b4_summary.json"),
                   "sql": {f.name: sha256(f) for f in sorted(SQL.glob("groups_*.sql"))}},
        "outputs": {f.name: {"sha256": sha256(f)} for f in sorted(out_dir.iterdir())},
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))
    write_report(rep / "report.md", manifest, checks, maps, drift_sum, switches, eval_df, common, stage,
                 period[period["map"].isin(headline)], when_text, p)
    failed = [c["id"] for c in checks if c["status"] == "FAIL"]
    print(f"done in {time.time() - t_start:.0f}s; checks failed: {failed or 'none'}")
    print(eval_df.to_string(index=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
