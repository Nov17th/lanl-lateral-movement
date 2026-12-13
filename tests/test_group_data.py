"""V6 data layer on a tiny synthetic network, with the real spread() from checks/lanl_spread_check.py."""
import json
from pathlib import Path

import pandas as pd
import pytest

from dashboard.group_data import (SERVERS, UNGROUPED, GroupStore, assemble, evidence, group_table,
                                  missing_inputs)

H = 3600
T0 = 10 * 86400          # day 11, so hosts can be past the 3-day proc warm-up


def _write(root: Path, logons: list[tuple]) -> Path:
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
    pd.DataFrame({"comp": ["S", "A", "B", "C", "D", "D"], "proc": ["p"] * 6,
                  "host_first_day": [1, 1, 1, 1, 10, 10]}).to_parquet(root / "curated" / "tv6" / "proc_new_flags.parquet")
    lp = root / "curated" / "tv6" / "logon_proc" / "day=11"
    lp.mkdir(parents=True)
    logons = [(t + T0, *rest) for t, *rest in logons]
    pd.DataFrame(logons, columns=["time", "src_user", "src_comp", "dst_comp", "dst_proc_day", "n_new_mature_10m"]
                 ).to_parquet(lp / "data_0.parquet")
    return root


LOGONS = [
    (500, "u9", "S", "X", 1, 0),          # before the seed time: never reached (look-back 0 in the tests)
    (2000, "u1", "S", "A", 1, 2),         # hop 1, group G001, new process after the logon
    (2100, "u1", "S", "B", 0, None),      # hop 1, G001, host had no proc data that day
    (2200, "u2", "S", "C", 1, 0),         # hop 1, shared server
    (3000, "u3", "A", "D", 1, 0),         # hop 2 within 24 h of A being reached; D in proc warm-up (first day 10)
    (2000 + 25 * H, "u3", "A", "E", 1, 0),  # hop 2 but 25 h after A was reached: outside the window
    (2300, "u1", "S", "A", 1, 0),         # a later logon to an already reached host: no new row
]


@pytest.fixture()
def store(tmp_path):
    root = _write(tmp_path, LOGONS)
    return GroupStore(root)


def test_missing_inputs_listed(tmp_path):
    assert set(missing_inputs(tmp_path)) == {"curated/tv6/b4/host_group.parquet", "curated/tv6/b4/group_summary.parquet",
                                             "curated/tv6/b4/b4_summary.json", "curated/tv6/logon_proc",
                                             "curated/tv6/proc_new_flags.parquet"}
    with pytest.raises(FileNotFoundError):
        GroupStore(tmp_path)


def test_spread_follows_window_and_maps_groups(store):
    sp = store.spread("S", T0 + 1000, lookback_s=0)
    h = sp.hosts.set_index("host")
    assert sorted(h.index) == ["A", "B", "C", "D"]                 # X before t0, E outside the 24 h window
    assert h.loc["D", "hop"] == 2 and h.loc["D", "via_host"] == "A"
    assert h.loc["A", "t"] == T0 + 2000                                   # first logon, not the later one
    assert h.loc["C", "column"] == SERVERS and h.loc["A", "column"] == "G001"
    assert h.loc["A", "new_proc"] is True or h.loc["A", "new_proc"] == True  # noqa: E712
    assert pd.isna(h.loc["B", "new_proc"])                           # no proc data is unknown, not "no"
    assert h.loc["C", "new_proc"] == False                           # noqa: E712
    assert pd.isna(h.loc["D", "new_proc"])                           # warm-up: n_new_mature is 0 there, so unknown
    assert sp.columns == ["G001", "G002", SERVERS]                   # groups by first contact, then servers
    assert sp.accounts == ["u1", "u2", "u3"]
    m = sp.matrix.set_index(["account", "column"])
    assert m.loc[("u1", "G001"), "n_hosts"] == 2 and m.loc[("u1", "G001"), "n_new_proc"] == 1
    assert m.loc[("u1", "G001"), "hosts"] == "A, B"


def test_look_back_and_horizon(store):
    assert store.spread("S", T0 + 1000 + H, lookback_s=H).t0 == T0 + 1000
    sp = store.spread("S", T0 + 1000, lookback_s=0, horizon_s=1150)       # only logons up to t = 2150
    assert sorted(sp.hosts["host"]) == ["A", "B"]


def test_group_table_ranks_groups_first(store):
    gt = group_table(store.spread("S", T0 + 1000, lookback_s=0), store.group_summary)
    assert gt["column"].tolist() == ["G001", "G002", SERVERS]
    g1 = gt.iloc[0]
    assert (g1["hosts_in_group"], g1["hosts_reached"], g1["share_reached"]) == (5, 2, 0.4)
    assert (g1["reached_with_proc_data"], g1["reached_new_process"]) == (1, 1)
    assert gt["cumulative_hosts_to_isolate"].tolist()[:2] == [5, 12]
    assert pd.isna(gt.iloc[2]["hosts_in_group"])                      # servers are not one isolatable unit


def test_seed_for_user_is_main_source_host(store):
    assert store.seed_for_user("u1", T0 + 2050) == "S"
    assert store.seed_for_user("nobody", T0 + 2050) is None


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
