"""V6 data layer on a tiny synthetic network, with the team's spread tree (analysis/spread.py) and V5's alert timing
(dashboard/spread_data.py). Both come from main; until this branch is merged there, these tests are skipped."""
import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

pytest.importorskip("analysis.spread", reason="analysis/spread.py is on main")
pytest.importorskip("dashboard.spread_data", reason="dashboard/spread_data.py is on main")

from analysis.spread import REMOTE_LOGON_SQL, spread_tree  # noqa: E402
from dashboard.group_data import (SERVERS, UNGROUPED, GroupStore, assemble, evidence, group_table,  # noqa: E402
                                  missing_inputs)

H = 3600
T0 = 10 * 86400                 # day 11, so hosts can be past the 3-day proc warm-up
T_ALERT = T0 + 25 * H + 1       # an alert on the hour from day 12 01:00
START = T_ALERT - 24 * H        # the tree starts 24 h before the alert
RAISED = T0 + 26 * H            # the alert exists once that hour is scored
LATER = T0 + 48 * H

# (seconds after T0, user, source, destination, dst_proc_day, n_new_mature_10m)
LOGONS = [
    (500, "u9", "S", "X", 1, 0),            # before the tree's start: never reached
    (100, "u4", "A", "F", 1, 0),            # u4's first logon to F, long before
    (2 * H, "u1", "S", "A", 1, 2),          # hop 1, group G001, new process after the logon
    (2 * H + 100, "u1", "S", "B", 0, None),  # hop 1, G001, host had no proc data that day
    (2 * H + 200, "u2", "S", "C", 1, 0),    # hop 1, shared server, another account on the seed host
    (2 * H + 300, "u1", "S", "A", 1, 0),    # a later logon to an already reached host: no new row
    (3 * H, "u3", "A", "D", 1, 0),          # new edge 1 h after A was reached: hop 2; D in proc warm-up
    (4 * H, "u4", "A", "F", 1, 0),          # not a new edge (u4 reached F before): not followed
    (5 * H, "u1", "K", "M", 1, 1),          # the account from another host: hop 1 of an account seed only
    (27 * H, "u3", "A", "E", 1, 0),         # new edge 25 h after A was reached: outside the 24 h window
    (30 * H, "u2", "S", "Y", 1, 0),         # hop 1, after the alert was raised
]


def _write(root: Path, out: Path) -> tuple[Path, Path]:
    gdir = root / "curated" / "tv6" / "b4"
    gdir.mkdir(parents=True)
    pd.DataFrame({
        "host": ["S", "A", "B", "C", "D", "E", "X"],
        "role": ["workstation", "workstation", "workstation", "server", "workstation", "workstation", "other"],
        "kind": ["group", "group", "group", "server", "group", "group", "single"],
        "group_id": ["G003", "G001", "G001", None, "G002", "G002", None],
        "group_size": [6, 5, 5, None, 7, 7, None],
    }).to_parquet(gdir / "host_group.parquet")
    pd.DataFrame({"group_id": ["G001", "G002", "G003"], "n_hosts": [5, 7, 6], "n_workstation": [5, 7, 6],
                  "n_other": [0, 0, 0], "n_accounts": [3, 4, 2]}).to_parquet(gdir / "group_summary.parquet")
    (gdir / "b4_summary.json").write_text(json.dumps({"evaluation_by_groups_touched": [
        {"map": "days 31-58", "groups_touched": "2-3", "new_targets": 27, "hit_rate": 0.37, "random": 0.032,
         "median_hosts_in_touched_groups": 262.0, "lift": 11.75},
        {"map": "days 1-58", "groups_touched": "2-3", "new_targets": 31, "hit_rate": 0.45, "random": 0.037,
         "median_hosts_in_touched_groups": 353.0, "lift": 12.16}]}))
    pd.DataFrame({"comp": ["S", "A", "B", "C", "D", "M", "Y"], "proc": ["p"] * 7,
                  "host_first_day": [1, 1, 1, 1, 10, 1, 1]}).to_parquet(root / "curated" / "tv6" / "proc_new_flags.parquet")
    rows = pd.DataFrame([(T0 + t, *rest) for t, *rest in LOGONS],
                        columns=["time", "src_user", "src_comp", "dst_comp", "dst_proc_day", "n_new_mature_10m"])
    rows["day"] = (rows["time"] - 1) // 86400 + 1
    for day, part in rows.groupby("day"):
        d = root / "curated" / "tv6" / "logon_proc" / f"day={day}"
        d.mkdir(parents=True)
        part.drop(columns="day").to_parquet(d / "data_0.parquet")
    tree = out / "analysis" / "spread"
    tree.mkdir(parents=True)
    con = duckdb.connect()
    con.register("rows", rows.assign(auth_orient="LogOn"))
    con.execute("CREATE TABLE clean_logon AS SELECT * FROM rows")
    con.execute(f"COPY ({REMOTE_LOGON_SQL}) TO '{tree / 'remote_logon.parquet'}' (FORMAT parquet)")
    return root, out


@pytest.fixture()
def roots(tmp_path):
    return _write(tmp_path / "data", tmp_path / "out")


@pytest.fixture()
def store(roots):
    return GroupStore(*roots)


def test_missing_inputs_listed(tmp_path):
    assert set(missing_inputs(tmp_path, tmp_path)) == {
        "LANL_DATA/curated/tv6/b4/host_group.parquet", "LANL_DATA/curated/tv6/b4/group_summary.parquet",
        "LANL_DATA/curated/tv6/b4/b4_summary.json", "LANL_DATA/curated/tv6/logon_proc",
        "LANL_DATA/curated/tv6/proc_new_flags.parquet", "LANL_OUT/analysis/spread/remote_logon.parquet"}
    with pytest.raises(FileNotFoundError):
        GroupStore(tmp_path, tmp_path)


def test_host_seed_follows_new_edges_and_maps_groups(store):
    sp = store.spread("host", "S", T_ALERT, RAISED)
    h = sp.hosts.set_index("host")
    # X before the start; F reached by a logon that is not a new edge; E outside the 24 h window; Y after the clock
    assert sorted(h.index) == ["A", "B", "C", "D"]
    assert h.loc["D", "hop"] == 2 and h.loc["D", "via_host"] == "A" and h.loc["D", "via_user"] == "u3"
    assert h.loc["A", "t"] == T0 + 2 * H                              # first logon, not the later one
    assert h.loc["C", "column"] == SERVERS and h.loc["A", "column"] == "G001"
    assert h.loc["A", "new_proc"] == True                             # noqa: E712
    assert pd.isna(h.loc["B", "new_proc"])                            # no proc data is unknown, not "no"
    assert h.loc["C", "new_proc"] == False                            # noqa: E712
    assert pd.isna(h.loc["D", "new_proc"])                            # warm-up: n_new_mature is 0 there, so unknown
    assert sp.columns == ["G001", "G002", SERVERS]                    # groups by first contact, then servers
    assert sp.accounts == ["u1", "u2", "u3"]
    m = sp.matrix.set_index(["account", "column"])
    assert m.loc[("u1", "G001"), "n_hosts"] == 2 and m.loc[("u1", "G001"), "n_new_proc"] == 1
    assert m.loc[("u1", "G001"), "hosts"] == "A, B"


def test_tree_is_the_team_tree(store, roots):
    """V6 shows exactly the hosts of analysis/spread.py's tree, the one V5 draws."""
    con = duckdb.connect()
    con.execute(f"CREATE VIEW remote_logon AS SELECT * FROM "
                f"read_parquet('{roots[1] / 'analysis' / 'spread' / 'remote_logon.parquet'}')")
    for seed_type, seed in (("host", "S"), ("user", "u1")):
        for now in (RAISED, LATER):
            nodes, _ = spread_tree(con, seed_type, seed, START, t_end=now)
            team = nodes[nodes["hop"] > 0][["host", "hop", "t_reached"]].sort_values("host")
            v6 = store.spread(seed_type, seed, T_ALERT, now).hosts[["host", "hop", "t"]].sort_values("host")
            assert team["host"].tolist() == v6["host"].tolist()
            assert team["hop"].tolist() == v6["hop"].tolist() and team["t_reached"].tolist() == v6["t"].tolist()


def test_look_back_is_24h_and_the_clock_cuts_the_tree(store):
    sp = store.spread("host", "S", T_ALERT, RAISED)
    assert sp.t0 == START == T_ALERT - 24 * H
    assert "Y" not in set(sp.hosts["host"])                            # after the clock: not known yet
    later = store.spread("host", "S", T_ALERT, LATER)
    assert set(later.hosts["host"]) == {"A", "B", "C", "D", "Y"}       # E stays out: outside the window
    assert later.hosts.set_index("host").loc["Y", "column"] == UNGROUPED   # not in the map


def test_account_seed_starts_from_the_account(store):
    sp = store.spread("user", "u1", T_ALERT, RAISED)
    h = sp.hosts.set_index("host")
    # every remote logon by u1 is hop 1, from any host (M from K); u2's logon from the same host S is not
    assert sorted(h.index) == ["A", "B", "D", "M"]
    assert h.loc["M", "hop"] == 1 and h.loc["M", "via_host"] == "K"
    assert h.loc["D", "hop"] == 2
    assert sp.seed_type == "user" and "u2" not in sp.accounts


def test_group_table_ranks_groups_first(store):
    gt = group_table(store.spread("host", "S", T_ALERT, RAISED), store.group_summary)
    assert gt["column"].tolist() == ["G001", "G002", SERVERS]
    g1 = gt.iloc[0]
    assert (g1["hosts_in_group"], g1["hosts_reached"], g1["share_reached"]) == (5, 2, 0.4)
    assert (g1["reached_with_proc_data"], g1["reached_new_process"]) == (1, 1)
    assert gt["cumulative_hosts_to_isolate"].tolist()[:2] == [5, 12]
    assert pd.isna(gt.iloc[2]["hosts_in_group"])                      # servers are not one isolatable unit


def test_no_logons_from_the_seed(store):
    sp = store.spread("host", "NOBODY", T_ALERT, LATER)
    assert sp.hosts.empty and sp.matrix.empty and sp.columns == []


def test_empty_spread_and_unknown_hosts():
    hg = pd.DataFrame({"host": ["A"], "role": ["workstation"], "kind": ["group"], "group_id": ["G001"],
                       "group_size": [5]})
    sp = assemble("S", 1, pd.DataFrame(columns=["host", "t", "hop", "via_user", "via_host"]), hg)
    assert sp.columns == [] and sp.matrix.empty
    sp = assemble("S", 1, pd.DataFrame({"host": ["Z"], "t": [5], "hop": [1], "via_user": ["u"], "via_host": ["S"]}), hg)
    assert sp.columns == [UNGROUPED]                                  # a host missing from the map is ungrouped


def test_evidence_defaults_to_conservative_map(store):
    ev = evidence(store.summary)
    assert ev["map"].unique().tolist() == ["days 31-58"] and ev.iloc[0]["hit_rate"] == 0.37


def test_new_process_flag_waits_for_the_window(store):
    """A host reached less than 10 min before the clock has no new-process flag yet: what starts after the logon is
    not known."""
    soon = store.spread("host", "S", T_ALERT, T0 + 2 * H + 300)
    assert pd.isna(soon.hosts.set_index("host").loc["A", "new_proc"])
    done = store.spread("host", "S", T_ALERT, T0 + 2 * H + 600)          # the window has just ended
    assert done.hosts.set_index("host").loc["A", "new_proc"] == True    # noqa: E712
