#!/usr/bin/env python3
"""Machine groups: two hosts belong together when the same accounts work on both (the method V6's daily maps use).

LANL has no host names, subnets or asset inventory, so the groups are guessed from behaviour; they are a hint
for reading a spread, not a fact.
  1. account -> hosts it uses (analysis/sql/groups_01_user_host.sql, from curated/edge_day)
  2. host pairs weighted by shared accounts, without shared servers and broad accounts (groups_02_host_pairs.sql)
  3. Louvain communities at the smallest --resolutions value whose largest group has <= --max-group hosts and
     whose seeds agree (pairwise adjusted Rand index >= --min-seed-ari)
  4. a second map on days 31-58 only (no labelled red team), so the attacker's own logons cannot shape it
  5. only after both maps are written, the labels: does the attacker's next new target fall in a group it has
     already touched more often than the size of those groups predicts?

    python -I analysis/machine_groups.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite

Reads   <LANL_OUT>/curated/edge_day, <LANL_OUT>/curated/dim_host.parquet, <LANL_OUT>/redteam
Writes  <data>/curated/tv6/b4/host_group.parquet     one row per host: role, kind, group, days 31-58 map
        <data>/curated/tv6/b4/group_summary.parquet  one row per group: hosts, roles, accounts that use it
        <data>/curated/tv6/b4/b4_summary.json        parameters (read by machine_groups_rolling.py) and the evaluation
        reports/tv6/machine_groups/: report.md, checks.json, resolution_scan.csv, eval*.csv, manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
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
from sklearn.metrics import adjusted_rand_score

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SQL = HERE / "sql"
# The main map uses all 58 days: it fixes the method and its parameters, which analysis/machine_groups_rolling.py
# reuses for the daily maps V6 reads (a map from all 58 days would show the analyst logons that have not happened
# yet). The days 31-58 map checks that the groups do not hinge on the attacker's own logons.
MAIN_DAYS = (1, 58)
QUIET_DAYS = (31, 58)   # no labelled red team


CHECK_COLUMNS = {"id": "ID", "check": "Check", "status": "Status", "value": "Value", "expect": "Expected"}
SCAN_COLUMNS = {"resolution": "Resolution", "groups": "Groups (>= 5 hosts)", "hosts_in_groups": "Hosts in them",
                "median_group": "Median group", "p90_group": "p90 group", "largest_group": "Largest group",
                "min_seed_ari": "Min seed ARI", "modularity": "Modularity"}
EVAL_COLUMNS = {"map": "Map", "history": "History", "new_targets_in_groups": "New grouped targets",
                "hit_rate": "Hit rate (touched groups)", "mean_baseline": "Random, same number of hosts", "lift": "Lift",
                "hit_rate_touched_hosts_only": "Touched hosts only",
                "median_hosts_in_touched_groups": "Median hosts in touched groups", "median_touched_hosts": "Median hosts touched"}
STAGE_COLUMNS = {"map": "Map", "groups_touched": "Groups touched", "new_targets": "New grouped targets",
                 "hit_rate": "Hit rate", "random": "Random, same number of hosts", "lift": "Lift",
                 "median_hosts_in_touched_groups": "Median hosts in touched groups"}
PCT = ".1%"


def q(path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def build_graph(con, edge_day_glob: str, days: tuple[int, int], cap_quantile: float):
    """Accounts -> hosts -> weighted host pairs for one day window.

    Returns (graph over non-server hosts, user_host frame, broad-account cap, pair count)."""
    con.execute(f"""CREATE OR REPLACE VIEW edge_day AS
        SELECT * FROM read_parquet('{edge_day_glob}', hive_partitioning = true)
        WHERE day BETWEEN {days[0]} AND {days[1]}""")
    con.execute("CREATE OR REPLACE TEMP TABLE user_host AS " + (SQL / "groups_01_user_host.sql").read_text())
    cap = int(con.execute(f"""SELECT quantile_disc(n, {cap_quantile})
                              FROM (SELECT user_id, COUNT(*) AS n FROM user_host GROUP BY user_id)""").fetchall()[0][0])
    con.execute(f"CREATE OR REPLACE TEMP TABLE group_params AS SELECT {cap} AS max_hosts_per_user")
    pairs = con.execute((SQL / "groups_02_host_pairs.sql").read_text()).df()
    nodes = sorted(r[0] for r in con.execute(
        "SELECT DISTINCT host FROM user_host WHERE host NOT IN (SELECT host FROM server_hosts)").fetchall())
    pairs = pairs.sort_values(["host_a", "host_b"], kind="stable")
    g = nx.Graph()
    g.add_nodes_from(nodes)
    g.add_weighted_edges_from(pairs[["host_a", "host_b", "weight"]].itertuples(index=False, name=None))
    uh = con.execute("SELECT user_id, host FROM user_host ORDER BY user_id, host").df()
    return g, uh, cap, len(pairs)


def communities(g: nx.Graph, resolution: float, seed: int) -> dict[str, int]:
    """Louvain; community index 0 = largest (ties: smallest host name), so ids do not depend on run order."""
    comms = nx.community.louvain_communities(g, weight="weight", resolution=resolution, seed=seed)
    order = sorted(comms, key=lambda c: (-len(c), min(c, key=lambda h: (len(h), h))))
    return {h: i for i, c in enumerate(order) for h in c}


def ari(a: dict, b: dict) -> float:
    common = sorted(set(a) & set(b))
    return float(adjusted_rand_score([a[h] for h in common], [b[h] for h in common]))


def label_hosts(hosts: pd.DataFrame, comm: dict[str, int], min_group: int, prefix: str = "G") -> pd.DataFrame:
    """hosts: host, role. Adds kind, group_id, group_size for one map."""
    out = hosts[["host"]].copy()
    sizes = pd.Series(comm).value_counts()
    cid = out["host"].map(comm)
    size = cid.map(sizes)
    big = sorted(int(c) for c in sizes[sizes >= min_group].index)     # already ordered by size
    gid = {c: f"{prefix}{i + 1:03d}" for i, c in enumerate(big)}
    out["kind"] = np.select(
        [hosts["role"].eq("server"), cid.isna(), size >= min_group, size >= 2],
        ["server", "no_logons", "group", "small"], default="single")
    out["group_id"] = [gid.get(int(c)) if pd.notna(c) and k == "group" else None for c, k in zip(cid, out["kind"])]
    out["group_size"] = np.where(out["kind"].eq("group"), size, np.nan)
    return out


def evaluate(rt: pd.DataFrame, hg: pd.DataFrame, map_name: str, reset_daily: bool,
             detail: list | None = None) -> dict:
    """Walk the labelled red team events in time order. For each event whose target is new (never a red team
    target before) and lies in a group: was that group already touched (any host of it seen as a red team
    source or target before)? Baseline: the share of grouped hosts that the touched groups hold at that
    moment, i.e. the hit rate of isolating that many hosts at random. Lift = hit rate / mean baseline."""
    kind = dict(zip(hg["host"], hg["kind"]))
    gid = dict(zip(hg["host"], hg["group_id"]))
    gsize = hg[hg["kind"] == "group"].groupby("group_id").size().to_dict()
    n_grouped = int(sum(gsize.values()))
    touched_hosts: set[str] = set()
    touched_groups: set[str] = set()
    targeted: set[str] = set()
    rows, day_prev = [], None
    for ev in rt.itertuples(index=False):
        if reset_daily and ev.day != day_prev:
            touched_hosts, touched_groups, targeted = set(), set(), set()
        day_prev = ev.day
        d = ev.dst_comp
        if d not in targeted and kind.get(d) == "group" and touched_hosts:
            cost = sum(gsize[g] for g in touched_groups)
            rows.append({"hit_group": gid[d] in touched_groups, "baseline": cost / n_grouped,
                         "hosts_in_touched_groups": cost, "touched_hosts": len(touched_hosts),
                         "touched_groups": len(touched_groups), "hit_host": d in touched_hosts})
        for h in (ev.src_comp, d):
            touched_hosts.add(h)
            if kind.get(h) == "group":
                touched_groups.add(gid[h])
        targeted.add(d)
    r = pd.DataFrame(rows)
    if detail is not None:
        detail.append(r.assign(map=map_name, history="same day" if reset_daily else "all earlier days"))
    hit = float(r["hit_group"].mean()) if len(r) else float("nan")
    base = float(r["baseline"].mean()) if len(r) else float("nan")
    return {"map": map_name, "history": "same day" if reset_daily else "all earlier days",
            "new_targets_in_groups": int(len(r)), "hit_rate": round(hit, 4), "mean_baseline": round(base, 4),
            "lift": round(hit / base, 2) if base else None,
            "hit_rate_touched_hosts_only": round(float(r["hit_host"].mean()), 4) if len(r) else None,
            "median_hosts_in_touched_groups": float(r["hosts_in_touched_groups"].median()) if len(r) else None,
            "median_touched_hosts": float(r["touched_hosts"].median()) if len(r) else None}


def md_table(df: pd.DataFrame, columns: dict[str, str], formats: dict[str, str] | None = None) -> str:
    """Markdown table of `columns` ({name: header}); `formats` = {name: format spec}, NaN shown as n/a."""
    cells = df[list(columns)].copy()
    for c, spec in (formats or {}).items():
        cells[c] = ["n/a" if pd.isna(v) else format(v, spec) for v in cells[c]]
    rows = ["| " + " | ".join(map(str, r)) + " |" for r in cells.itertuples(index=False)]
    return "\n".join(["| " + " | ".join(columns.values()) + " |", "|" + "---|" * len(columns), *rows])


def write_report(path: Path, manifest: dict, summary: dict, checks: list, scan: pd.DataFrame,
                 evals: pd.DataFrame, by_stage: pd.DataFrame) -> None:
    p, m, rt = summary["params"], summary["map"], summary["redteam"]

    def counts(d: dict) -> str:
        return ", ".join(f"{k} {v:,}" for k, v in d.items())

    lines = [
        "# Machine groups", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s). "
        "Do not edit by hand; rerun the script. Method: `docs/tv6-iteration-log.md`.", "",
        "## Checks (no labels)", "", md_table(pd.DataFrame(checks), CHECK_COLUMNS), "",
        f"## Resolution scan (chosen: {p['resolution']:g})", "",
        md_table(scan, SCAN_COLUMNS, {"resolution": "g", "hosts_in_groups": ",", "median_group": ".0f", "p90_group": ".0f"}), "",
        "## Map", "",
        f"- Hosts by kind: {counts(m['kinds'])}",
        f"- Broad accounts left out of the grouping: more than {p['max_hosts_per_user']} hosts",
        f"- Agreement with the days 31-58 map (adjusted Rand index): {m['ari_vs_days_31_58']}", "",
        "## Red team (read only after the map was written)", "",
        f"- {rt['events']} labelled events, {rt['targets']} target hosts",
        f"- Target hosts by kind: {counts(rt['target_kinds'])}; on the days 31-58 map: "
        f"{counts(rt['target_kinds_days_31_58_map'])}",
        f"- Grouped targets fall in {rt['groups_with_targets']} groups; the 5 largest hold {rt['targets_in_top5_groups']}", "",
        "## Is the next new target in a group the attacker already touched?", "",
        md_table(evals, EVAL_COLUMNS, {"hit_rate": PCT, "mean_baseline": PCT, "hit_rate_touched_hosts_only": PCT,
                                       "median_hosts_in_touched_groups": ".0f", "median_touched_hosts": ".0f"}), "",
        "## Same day, by number of groups touched", "",
        md_table(by_stage, STAGE_COLUMNS, {"hit_rate": PCT, "random": PCT, "median_hosts_in_touched_groups": ".0f"}), "",
        "Labels are incomplete, so a miss may still be an attacked host. The days 31-58 map is the conservative one: "
        "the attacker's own logons cannot shape it.",
    ]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lanl-out", default=os.environ.get("LANL_OUT"), help="folder holding curated/ and redteam/")
    ap.add_argument("--data", required=True, help="data root; outputs go to <data>/curated/tv6/b4")
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "machine_groups"))
    ap.add_argument("--resolutions", default="1,2,3,5,8")
    ap.add_argument("--seeds", default="0,1,2", help="the first one is the main map")
    ap.add_argument("--max-group", type=int, default=500, help="largest group allowed (hosts)")
    ap.add_argument("--min-seed-ari", type=float, default=0.7)
    ap.add_argument("--min-group", type=int, default=5, help="smaller communities count as ungrouped")
    ap.add_argument("--cap-quantile", type=float, default=0.99, help="broad accounts: more hosts than this quantile")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")

    t_start = time.time()
    lanl, data, rep = Path(args.lanl_out), Path(args.data), Path(args.reports)
    out_dir, tmp_dir = data / "curated" / "tv6" / "b4", data / "curated" / "tv6" / "b4.__tmp__"
    if out_dir.exists() and not args.overwrite:
        sys.exit(f"{out_dir} exists; pass --overwrite to replace it")
    resolutions = [float(x) for x in args.resolutions.split(",")]
    seeds = [int(x) for x in args.seeds.split(",")]
    edge_day_glob = q(lanl / "curated" / "edge_day" / "day=*" / "*.parquet")
    dim_host_p = lanl / "curated" / "dim_host.parquet"
    checks: list[dict] = []

    def check(cid: str, name: str, ok: bool, value, expect) -> None:
        checks.append({"id": cid, "check": name, "status": "PASS" if ok else "FAIL", "value": value, "expect": expect})
        print(f"{cid} {'PASS' if ok else 'FAIL'}: {name}: {value} (expect {expect})")

    con = duckdb.connect()
    con.execute(f"SET threads = {args.threads}")
    con.execute(f"CREATE VIEW server_hosts AS SELECT host FROM read_parquet('{q(dim_host_p)}') WHERE role = 'server'")
    hosts = con.execute(f"SELECT host, role FROM read_parquet('{q(dim_host_p)}') ORDER BY host").df()

    # ---- main map: graph, resolution scan --------------------------------------------------------------
    g, uh, cap, n_pairs = build_graph(con, edge_day_glob, MAIN_DAYS, args.cap_quantile)
    g2, _, cap2, n_pairs2 = build_graph(con, edge_day_glob, MAIN_DAYS, args.cap_quantile)
    same_graph = (cap == cap2 and n_pairs == n_pairs2 and sorted(g.edges(data="weight")) == sorted(g2.edges(data="weight")))
    check("K1", "the SQL gives the same weighted graph twice (no float-order noise)", same_graph,
          f"{g.number_of_nodes():,} hosts, {g.number_of_edges():,} pairs", "identical")
    del g2
    scan, maps = [], {}
    for r in resolutions:
        per_seed = {s: communities(g, r, s) for s in seeds}
        maps[r] = per_seed
        sizes = pd.Series(per_seed[seeds[0]]).value_counts()
        big = sizes[sizes >= args.min_group]
        aris = [ari(per_seed[a], per_seed[b]) for a, b in itertools.combinations(seeds, 2)]
        comms = [{h for h, c in per_seed[seeds[0]].items() if c == i} for i in range(len(sizes))]
        scan.append({"resolution": r, "groups": int(len(big)), "hosts_in_groups": int(big.sum()),
                     "median_group": float(big.median()), "p90_group": float(big.quantile(0.9)),
                     "largest_group": int(big.max()), "min_seed_ari": round(min(aris), 3),
                     "modularity": round(nx.community.modularity(g, comms, weight="weight", resolution=r), 3)})
        print(f"resolution {r}: {scan[-1]}")
    scan_df = pd.DataFrame(scan)
    ok_res = scan_df[(scan_df["largest_group"] <= args.max_group) & (scan_df["min_seed_ari"] >= args.min_seed_ari)]
    check("K2", f"some resolution keeps every group <= {args.max_group} hosts with seed ARI >= {args.min_seed_ari}",
          len(ok_res) > 0, ok_res["resolution"].tolist(), "at least one")
    if not len(ok_res):
        print("no resolution meets the rule; outputs not written")
        return 1
    res = float(ok_res["resolution"].min())
    main_comm = maps[res][seeds[0]]

    # ---- robustness map: days 31-58 only, same parameters ------------------------------------------------
    gq, _, cap_q, _ = build_graph(con, edge_day_glob, QUIET_DAYS, args.cap_quantile)
    q_comm = communities(gq, res, seeds[0])
    ari_q = ari(main_comm, q_comm)

    hg = hosts.copy()
    lab = label_hosts(hosts, main_comm, args.min_group)
    labq = label_hosts(hosts, q_comm, args.min_group, prefix="Q")
    hg["kind"], hg["group_id"], hg["group_size"] = lab["kind"], lab["group_id"], lab["group_size"]
    hg["kind_q31_58"], hg["group_id_q31_58"] = labq["kind"], labq["group_id"]
    hg["group_size"] = hg["group_size"].astype("Int64")

    # accounts per group (accounts kept for grouping, i.e. not broad, with >= 1 host in the group)
    n_hosts_user = uh.groupby("user_id").size()
    kept_users = n_hosts_user[n_hosts_user <= cap].index
    uh_g = uh[uh["user_id"].isin(kept_users)].merge(hg[["host", "group_id"]].dropna(), on="host")
    acc = uh_g.groupby("group_id")["user_id"].nunique().rename("n_accounts")
    gs = (hg[hg["kind"] == "group"].groupby("group_id")
          .agg(n_hosts=("host", "size"), n_workstation=("role", lambda s: int((s == "workstation").sum())),
               n_other=("role", lambda s: int((s == "other").sum())))
          .join(acc).reset_index())
    gs["n_accounts"] = gs["n_accounts"].fillna(0).astype("int64")

    # ---- checks on the map (no labels) -------------------------------------------------------------------
    sel = scan_df.set_index("resolution").loc[res]
    n_server = int((hosts["role"] == "server").sum())
    check("K3", "every host of dim_host has one row and one kind", len(hg) == len(hosts) and hg["host"].is_unique
          and hg["kind"].notna().all(), f"{len(hg):,} hosts", f"{len(hosts):,}")
    check("K4", "servers in the map = dim_host role 'server'", int((hg["kind"] == "server").sum()) == n_server,
          int((hg["kind"] == "server").sum()), n_server)
    check("K5", "no server is inside a group", not hg.loc[hg["kind"] == "server", "group_id"].notna().any(), "none", "none")
    check("K6", "group sizes add up", int(gs["n_hosts"].sum()) == int((hg["kind"] == "group").sum()),
          int(gs["n_hosts"].sum()), int((hg["kind"] == "group").sum()))
    check("K7", f"chosen resolution {res:g}: largest group <= {args.max_group}", int(sel["largest_group"]) <= args.max_group,
          int(sel["largest_group"]), f"<= {args.max_group}")
    check("K8", "hosts the graph has but dim_host lacks", len(set(g.nodes) - set(hosts["host"])) == 0,
          len(set(g.nodes) - set(hosts["host"])), 0)
    failed = [c for c in checks if c["status"] == "FAIL"]
    if failed:
        print(f"{len(failed)} check(s) FAILED; outputs not written")
        return 1

    # ---- write the map (before any label is read) --------------------------------------------------------
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)
    hg.to_parquet(tmp_dir / "host_group.parquet", index=False, compression="zstd")
    gs.to_parquet(tmp_dir / "group_summary.parquet", index=False, compression="zstd")
    params = {"resolution": res, "seed": seeds[0], "seeds_checked": seeds, "max_group": args.max_group,
              "min_seed_ari": args.min_seed_ari, "min_group": args.min_group, "cap_quantile": args.cap_quantile,
              "max_hosts_per_user": cap, "max_hosts_per_user_q31_58": cap_q, "main_days": list(MAIN_DAYS),
              "robustness_days": list(QUIET_DAYS)}

    # ---- labels: only from here on -------------------------------------------------------------------------
    rt = con.execute(f"""SELECT DISTINCT time, "user" AS user_id, src_comp, dst_comp,
                                CAST(FLOOR((time - 1) / 86400) + 1 AS INTEGER) AS day
                         FROM read_parquet('{q(lanl / 'redteam' / 'day=*' / '*.parquet')}', hive_partitioning = true)
                         ORDER BY time, user_id, src_comp, dst_comp""").df()
    targets = rt["dst_comp"].drop_duplicates()
    kinds_t = hg.set_index("host").reindex(targets)["kind"].fillna("not in dim_host").value_counts().to_dict()
    kinds_tq = hg.set_index("host").reindex(targets)["kind_q31_58"].fillna("not in dim_host").value_counts().to_dict()
    grp_t = hg.set_index("host").reindex(targets)["group_id"].dropna()
    evals, detail = [], []
    for map_name, cols in (("days 1-58", ("kind", "group_id")), ("days 31-58", ("kind_q31_58", "group_id_q31_58"))):
        hm = hg[["host", cols[0], cols[1]]].rename(columns={cols[0]: "kind", cols[1]: "group_id"})
        for reset in (False, True):
            evals.append(evaluate(rt, hm, map_name, reset, detail))
    eval_df = pd.DataFrame(evals)
    # Added after the first results: isolating whole groups costs more as more groups are touched, so split the
    # same-day walk by how many groups were touched at that moment.
    det = pd.concat(detail, ignore_index=True)
    det = det[det["history"] == "same day"].copy()
    det["groups_touched"] = pd.cut(det["touched_groups"], [0, 1, 3, 10, 10_000], labels=["1", "2-3", "4-10", "> 10"])
    by_stage = (det.groupby(["map", "groups_touched"], observed=True)
                .agg(new_targets=("hit_group", "size"), hit_rate=("hit_group", "mean"), random=("baseline", "mean"),
                     median_hosts_in_touched_groups=("hosts_in_touched_groups", "median"))
                .reset_index())
    by_stage["lift"] = (by_stage["hit_rate"] / by_stage["random"]).round(2)
    summary = {"script": "analysis/machine_groups.py", "params": params,
               "map": {"groups": int(sel["groups"]), "hosts_in_groups": int(sel["hosts_in_groups"]),
                       "median_group": float(sel["median_group"]), "largest_group": int(sel["largest_group"]),
                       "min_seed_ari": float(sel["min_seed_ari"]), "ari_vs_days_31_58": round(ari_q, 3),
                       "kinds": hg["kind"].value_counts().to_dict()},
               "redteam": {"events": int(len(rt)), "targets": int(len(targets)), "target_kinds": kinds_t,
                           "target_kinds_days_31_58_map": kinds_tq, "groups_with_targets": int(grp_t.nunique()),
                           "targets_in_top5_groups": int(grp_t.value_counts().head(5).sum())},
               "evaluation": evals,
               "evaluation_by_groups_touched": by_stage.round(4).to_dict(orient="records")}
    (tmp_dir / "b4_summary.json").write_text(json.dumps(summary, indent=1, default=str))
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.move(str(tmp_dir), str(out_dir))

    rep.mkdir(parents=True, exist_ok=True)
    scan_df.to_csv(rep / "resolution_scan.csv", index=False)
    eval_df.to_csv(rep / "eval.csv", index=False)
    by_stage.to_csv(rep / "eval_by_stage.csv", index=False)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))
    manifest = {
        "script": "analysis/machine_groups.py", "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "duckdb": duckdb.__version__, "pandas": pd.__version__,
                     "networkx": nx.__version__},
        "params": params,
        "inputs": {"edge_day": edge_day_glob, "dim_host.parquet": sha256(dim_host_p),
                   "sql": {p.name: sha256(p) for p in sorted(SQL.glob("groups_*.sql"))}},
        "outputs": {p.name: {"sha256": sha256(p)} for p in sorted(out_dir.iterdir())},
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))

    write_report(rep / "report.md", manifest, summary, checks, scan_df, eval_df, by_stage)
    print(f"done in {time.time() - t_start:.0f}s; resolution {res:g}, ARI vs days 31-58 {ari_q:.2f}")
    print(eval_df.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
