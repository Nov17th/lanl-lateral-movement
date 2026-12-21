#!/usr/bin/env python3
"""Q4 against the red team labels: are the labelled steps in the logon log, which labelled targets the spread tree
reaches, and how high V5's check order puts them.

    python analysis/evaluate_spread.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/q4]

Reads   <out>/auth/day=N/*.parquet                   raw auth, the log the labels were taken from
        <out>/redteam/day=N/*.parquet                labels
        <out>/analysis/spread/remote_logon.parquet   the logons the tree follows (python analysis/spread.py)
Writes  <out>/analysis/spread/label_steps.csv        one row per labelled step: how it matches auth, and the
                                                     destination auth gives when it is another host
        <out>/analysis/spread/missed_targets.csv     one row per labelled target a tree does not reach
        <reports>/label_match.csv     labelled steps per source host: in auth with the same destination, in auth at
                                      the same second, account and source but to another host, not in auth
        <reports>/targets.csv         per tree: hosts reached (every hop), labelled targets, found, missed, and the
                                      missed ones whose steps auth gives to another host that the tree reaches
        <reports>/check_order.csv     per tree and ranking: distinct states and mean average precision on hop 1
        <reports>/hop1_groups.csv     per tree at the end of the data: hop 1 hosts in V5's groups (relay, new edge,
                                      old edge) and how many of them are labelled targets

The first two files name users and hosts, so they stay in the data folder. The reports hold counts only.

One tree per red team source host, as V5 draws it in evaluation: the alert is the host's first labelled step, the
tree starts LOOK_BACK_H earlier and runs to the end of the data. Check order: every hour after the alert is raised,
the final tree cut at that hour (the tree known then, see analysis.spread) is ranked, its hop 1 hosts are scored
against the targets labelled by then (from any red team host), and each distinct state counts once.
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from analysis.spread import HOUR, open_redteam, open_remote_logon, sql_path  # noqa: E402
from dashboard import spread_data as sd  # noqa: E402

END = sd.LAST_DAY * sd.DAY
HOPS = 2  # V5's default; the check order ranks the hosts drawn
SAME, OTHER, NONE = "same destination", "other destination", "not in auth"


def open_auth(con, out):
    """A view named auth over the raw auth of the days that have labelled steps."""
    days = [d for (d,) in con.execute("SELECT DISTINCT day FROM redteam ORDER BY day").fetchall()]
    files = [sql_path(Path(out) / "auth" / f"day={d}" / "*.parquet") for d in days]
    con.execute(f"CREATE OR REPLACE VIEW auth AS SELECT * FROM read_parquet({files}, hive_partitioning=true)")


def label_steps(con):
    """Each labelled step (identical rows kept, as in the label file) with how it matches auth: the same second,
    account and source host, and then the same destination or another one."""
    return con.execute(f"""
        WITH rt AS (SELECT row_number() OVER (ORDER BY time, src_comp, "user", dst_comp) AS step, * FROM redteam),
        a AS (SELECT DISTINCT time, src_user, src_comp, dst_comp FROM auth
              WHERE src_comp IN (SELECT src_comp FROM rt) AND time IN (SELECT time FROM rt))
        SELECT rt.step, rt.time, rt."user", rt.src_comp, rt.dst_comp,
               CASE WHEN bool_or(a.dst_comp = rt.dst_comp) THEN '{SAME}'
                    WHEN count(a.dst_comp) > 0 THEN '{OTHER}' ELSE '{NONE}' END AS match,
               CASE WHEN NOT bool_or(a.dst_comp = rt.dst_comp)
                    THEN string_agg(DISTINCT a.dst_comp, ' ' ORDER BY a.dst_comp) END AS auth_dst
        FROM rt LEFT JOIN a ON a.time = rt.time AND a.src_user = rt."user" AND a.src_comp = rt.src_comp
        GROUP BY ALL ORDER BY rt.step""").df()


def label_match(steps):
    """Labelled steps per source host and how they match auth, with a total row."""
    table = pd.crosstab(steps["src_comp"], steps["match"]).reindex(columns=[SAME, OTHER, NONE], fill_value=0)
    table.insert(0, "steps", table.sum(axis=1))
    table = table.sort_values("steps", ascending=False)
    table.loc["all"] = table.sum()
    return table.rename_axis("src_comp").reset_index()


def final_tree(con, seed):
    """(start, alert time, tree at the end of the data) for a red team source host."""
    t_alert = con.execute("SELECT min(time) FROM redteam WHERE src_comp = ?", [seed]).fetchone()[0]
    start = sd.start_of(t_alert)
    evts = sd.events(con, "host", seed, start)
    return start, t_alert, sd.tree_at(evts, "host", seed, start, END)


def missed_targets(con, seed, start, nodes, steps):
    """(number of targets labelled from seed since start, the ones the tree does not reach): for each, its steps, how
    many of them auth gives to another host, that host and whether the tree reaches it."""
    _, targets = sd.red_team_targets(sd.red_team_steps(con), "host", seed, start, END)
    reached = set(nodes["host"])
    own = steps[(steps["src_comp"] == seed) & (steps["time"] >= start)]
    rows = []
    for target in sorted(targets - reached):
        mine = own[own["dst_comp"] == target]
        other = sorted({h for v in mine["auth_dst"].dropna() for h in v.split()})
        rows.append({"tree": seed, "target": target, "steps": len(mine),
                     "steps_other_destination": int((mine["match"] == OTHER).sum()), "auth_dst": " ".join(other),
                     "auth_dst_in_tree": bool(other) and all(h in reached for h in other)})
    return len(targets), pd.DataFrame(rows, columns=["tree", "target", "steps", "steps_other_destination",
                                                     "auth_dst", "auth_dst_in_tree"])


def average_precision(relevant):
    """AP of a ranked list given as booleans; None when nothing in it is relevant."""
    relevant = np.asarray(relevant, dtype=bool)
    if not relevant.any():
        return None
    precision = np.cumsum(relevant) / np.arange(1, len(relevant) + 1)
    return float(precision[relevant].mean())


def random_ap(n, r):
    """Expected AP of a random order of n hosts, r of them relevant: exactly, as the share r / n is only its limit for
    large n."""
    if r == 0:
        return None
    if n == 1:
        return 1.0
    h = sum(1 / k for k in range(1, n + 1))
    return h / n + (r - 1) * (n - h) / (n * (n - 1))


# Other orders of the hop 1 hosts, to compare with V5's rule: sort keys and their directions.
RANKINGS = {
    "relays first, then newest": (["relay", "t_reached"], [False, False]),
    "relays first, then earliest": (["relay", "t_reached"], [False, True]),
    "old edges first, then earliest": (["is_new", "t_reached"], [True, True]),
    "earliest first": (["t_reached"], [True]),
    "newest first": (["t_reached"], [False]),
}


def check_order_states(nodes, t_raised, label_time):
    """The distinct states of the tree after the alert. A state is the hop 1 hosts in V5's order, with relay, is_new,
    t_reached and whether each is a target labelled by then; it changes when a host is reached, a relay's count of
    hosts reached through it changes (V5's order) or a host gets its label. label_time: when each host was first
    labelled, from any source."""
    states, seen, last = [], set(), None
    reached, labelled = np.sort(nodes["t_reached"].to_numpy()), np.sort(np.fromiter(label_time.values(), float))
    for now in range(t_raised, END + 1, HOUR):
        # Hosts and labels only ever add up, so the state can change only when one of the two counts does.
        counts = (np.searchsorted(reached, now, "right"), np.searchsorted(labelled, now, "right"))
        if counts == last:
            continue
        last = counts
        cut = nodes[nodes["t_reached"] <= now]
        order = sd.check_order(cut[cut["hop"] <= HOPS], now)
        hop1 = order[order["hop"] == 1]
        targets = [host for host, t in label_time.items() if t <= now]
        hop1 = hop1.assign(relay=hop1["tier"] == 1, relevant=hop1["host"].isin(targets).to_numpy(dtype=bool))
        key = tuple(zip(hop1["host"], hop1["reached_through"], hop1["relevant"]))
        if key not in seen:
            seen.add(key)
            states.append(hop1[["host", "relay", "is_new", "t_reached", "relevant"]].reset_index(drop=True))
    return states


def hop1_groups(state):
    """Hosts and labelled targets per V5 group of a state's hop 1 hosts."""
    group = np.select([state["relay"], state["is_new"].astype(bool)], ["relay", "new edge"], "old edge")
    table = state.groupby(group)["relevant"].agg(hosts="size", labelled="sum")
    return table.reindex(["relay", "new edge", "old edge"], fill_value=0).rename_axis("group").reset_index()


def ranked(state, name):
    """The state's hosts in the order of a ranking: V5's own order, or one of RANKINGS (ties by host name)."""
    if name == "V5 rule":
        return state
    by, ascending = RANKINGS[name]
    return state.sort_values(by + ["host"], ascending=ascending + [True])


def check_order_ap(states):
    """(states scored, mean AP per ranking) over the states that have a labelled host on hop 1."""
    scored = [s for s in states if s["relevant"].any()]
    result = {name: np.mean([average_precision(ranked(s, name)["relevant"]) for s in scored])
              for name in ["V5 rule", *RANKINGS]}
    result["random (expected)"] = np.mean([random_ap(len(s), int(s["relevant"].sum())) for s in scored])
    return len(scored), result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit")
    ap.add_argument("--reports", default=str(HERE.parent / "reports" / "q4"), help="folder for the CSV files")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out, reports = Path(args.out), Path(args.reports)
    rows_dir = out / "analysis" / "spread"

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    if not open_redteam(con, out):
        sys.exit(f"{out / 'redteam'} not found: the labels are needed")
    open_remote_logon(con, sd.remote_logon_path(out))
    open_auth(con, out)

    steps = label_steps(con)
    match = label_match(steps)
    label_time = dict(con.execute("SELECT dst_comp, min(time) FROM redteam GROUP BY dst_comp").fetchall())

    target_rows, missed_all, order_rows, group_rows = [], [], [], []
    seeds = con.execute("SELECT src_comp FROM redteam GROUP BY src_comp ORDER BY count(*) DESC, src_comp").fetchall()
    for (seed,) in seeds:
        start, t_alert, nodes = final_tree(con, seed)
        n_targets, missed = missed_targets(con, seed, start, nodes, steps)
        missed_all.append(missed)
        moved = missed["steps_other_destination"] == missed["steps"]
        target_rows.append({"tree": seed, "hosts_reached": len(nodes), "targets": n_targets,
                            "found": n_targets - len(missed), "missed": len(missed),
                            "missed_all_steps_to_another_host": int(moved.sum()),
                            "of_which_that_host_in_tree": int((moved & missed["auth_dst_in_tree"]).sum())})
        states = check_order_states(nodes, sd.raised_at(t_alert), label_time)
        group_rows.append(hop1_groups(states[-1]).assign(tree=seed))
        n_states, ap_by_ranking = check_order_ap(states)
        order_rows += [{"tree": seed, "ranking": name, "states": n_states, "mean_ap": value}
                       for name, value in ap_by_ranking.items()]

    targets = pd.DataFrame(target_rows)
    order = pd.DataFrame(order_rows)
    mean = order.groupby("ranking", sort=False)["mean_ap"].mean().reset_index().assign(tree="mean of trees")
    order = pd.concat([order, mean]).round({"mean_ap": 3}).astype({"states": "Int64"})

    rows_dir.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    steps.to_csv(rows_dir / "label_steps.csv", index=False)
    pd.concat(missed_all).to_csv(rows_dir / "missed_targets.csv", index=False)
    match.to_csv(reports / "label_match.csv", index=False)
    targets.to_csv(reports / "targets.csv", index=False)
    groups = pd.concat(group_rows)[["tree", "group", "hosts", "labelled"]]
    groups.to_csv(reports / "hop1_groups.csv", index=False)
    order.to_csv(reports / "check_order.csv", index=False, columns=["tree", "ranking", "states", "mean_ap"])
    for table in (match, targets, order, groups):
        print(table.to_string(index=False), end="\n\n")
    print(f"Row-level files in {rows_dir}; counts in {reports}")


if __name__ == "__main__":
    main()
