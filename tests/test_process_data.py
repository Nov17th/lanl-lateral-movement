"""Tests for dashboard/process_data.py on a small invented fixture (not LANL data)."""
import duckdb
import pandas as pd
import pytest

from dashboard.process_data import ProcessStore, missing_inputs, relative_clock, resolve_context

D1 = 0          # day 1 covers seconds 1..86400
D2 = 86400      # day 2 covers seconds 86401..172800

PROC = [  # time, comp, user, proc, acct_kind
    (D1 + 500, "C_SYN_X", "C_SYN_X$@D", "P_C", "machine"),      # warm-up new process
    (D1 + 600, "C_SYN_X", "C_SYN_X$@D", "P_Z", "machine"),
    (D2 + 30, "C_SYN_X", "C_SYN_X$@D", "P_D", "machine"),       # 80 s after a logon on day 1
    (D2 + 100, "C_SYN_X", "C_SYN_X$@D", "P_Z", "machine"),
    (D2 + 1000, "C_SYN_X", "U_SYN_1@D", "P_A", "user"),         # same second, two accounts
    (D2 + 1000, "C_SYN_X", "C_SYN_X$@D", "P_A", "machine"),
    (D2 + 3600, "C_SYN_X", "C_SYN_X$@D", "P_B", "machine"),     # widespread, no logon before
    (D2 + 4000, "C_SYN_X", "C_SYN_X$@D", "P_A", "machine"),     # not new any more
    (D2 + 1000, "C_SYN_Y", "C_SYN_Y$@D", "P_Y", "machine"),     # other host
]
FLAGS = [  # comp, proc, first_time, first_day, host_first_day, host_age_days, n_hosts_new_24h
    ("C_SYN_X", "P_C", D1 + 500, 1, 1, 0, 1),
    ("C_SYN_X", "P_Z", D1 + 600, 1, 1, 0, 1),
    ("C_SYN_X", "P_D", D2 + 30, 2, 1, 5, 3),
    ("C_SYN_X", "P_A", D2 + 1000, 2, 1, 5, 1),
    ("C_SYN_X", "P_B", D2 + 3600, 2, 1, 5, 150),
    ("C_SYN_Y", "P_Y", D2 + 1000, 2, 2, 5, 1),
]
RARITY = [("P_A", 3), ("P_B", 900), ("P_C", 50), ("P_D", 2), ("P_Y", 1), ("P_Z", 1000)]
LOGONS = [  # time, src_user, src_comp, dst_comp, n_new_mature_10m
    (D1 + 86350, "U_SYN_3@D", "C_SYN_S3", "C_SYN_X", 1),        # day 1, 80 s before P_D
    (D2 + 300, "U_SYN_2@D", "C_SYN_S2", "C_SYN_X", 0),          # 700 s before P_A: outside the window
    (D2 + 400, "U_SYN_1@D", "C_SYN_S1", "C_SYN_X", 1),          # exactly 600 s before P_A: inside
    (D2 + 900, "U_SYN_4@D", "C_SYN_S4", "C_SYN_Y", 1),          # other host
    (D2 + 500, "U_SYN_1@D", "C_SYN_S1", "C_SYN_Y", 0),          # same account, same hour, nothing new after
]


def _write(con, df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    con.register("tmp_df", df)
    con.execute(f"COPY (SELECT * FROM tmp_df) TO '{path}' (FORMAT parquet)")
    con.unregister("tmp_df")


@pytest.fixture()
def store(tmp_path):
    con = duckdb.connect()
    proc = pd.DataFrame(PROC, columns=["time", "comp", "user", "proc", "acct_kind"])
    proc["day"] = (proc["time"] - 1) // 86400 + 1
    for day, part in proc.groupby("day"):
        _write(con, part.drop(columns="day"), tmp_path / "clean" / "proc" / f"day={day}" / "data_0.parquet")
    _write(con, pd.DataFrame(FLAGS, columns=["comp", "proc", "first_time", "first_day", "host_first_day",
                                             "host_age_days", "n_hosts_new_24h"]),
           tmp_path / "curated" / "tv6" / "proc_new_flags.parquet")
    _write(con, pd.DataFrame(RARITY, columns=["proc", "n_hosts"]), tmp_path / "curated" / "tv6" / "proc_rarity.parquet")
    lg = pd.DataFrame(LOGONS, columns=["time", "src_user", "src_comp", "dst_comp", "n_new_mature_10m"])
    lg["n_new_lt10_10m"] = lg["n_new_mature_10m"]
    lg["n_new_lt50_10m"] = lg["n_new_lt100_10m"] = lg["n_new_lt500_10m"] = lg["n_new_mature_10m"]
    lg["day"] = (lg["time"] - 1) // 86400 + 1
    for day, part in lg.groupby("day"):
        _write(con, part.drop(columns="day"),
               tmp_path / "curated" / "tv6" / "logon_proc" / f"day={day}" / "data_0.parquet")
    return ProcessStore(tmp_path)


def test_new_processes_are_categorised_and_linked_to_the_last_logon(store):
    a = store.host_activity("C_SYN_X", 2, 2)
    ns = a.new_starts.set_index("proc")
    assert list(a.new_starts["proc"]) == ["P_D", "P_A", "P_B"]          # chronological, day 2 only
    assert ns.loc["P_A", "category"] == "local"
    assert ns.loc["P_B", "category"] == "widespread"                   # 150 hosts >= 100
    # window is inclusive: the logon exactly 600 s before counts, the one 700 s before does not
    assert ns.loc["P_A", "logon_users"] == "U_SYN_1@D"
    assert ns.loc["P_A", "secs_after_logon"] == 600
    assert ns.loc["P_A", "n_logons_before"] == 1
    # a logon just before midnight is still linked to a process just after it
    assert ns.loc["P_D", "logon_sources"] == "C_SYN_S3"
    assert ns.loc["P_D", "secs_after_logon"] == 80
    assert pd.isna(ns.loc["P_B", "logon_time"]) and ns.loc["P_B", "n_logons_before"] == 0


def test_same_second_accounts_are_merged_into_one_row(store):
    a = store.host_activity("C_SYN_X", 2, 2)
    rows = a.new_starts[a.new_starts["proc"] == "P_A"]
    assert len(rows) == 1
    assert rows.iloc[0]["accounts"] == "C_SYN_X$@D, U_SYN_1@D"


def test_warmup_day_range_and_coverage(store):
    a = store.host_activity("C_SYN_X", 1, 3)
    assert a.new_starts.set_index("proc").loc["P_C", "category"] == "warmup"
    assert a.days_with_proc == [1, 2]                                  # day 3 has no data: unknown, not quiet
    assert a.n_starts == 8 and a.n_procs == 5


def test_other_hosts_do_not_leak_in(store):
    a = store.host_activity("C_SYN_X", 1, 2)
    assert "P_Y" not in set(a.new_starts["proc"])
    assert set(a.logons_new["src_user"]) == {"U_SYN_3@D", "U_SYN_1@D"}  # only logons followed by a new process
    assert a.n_logons_in == 3


def test_host_without_data(store):
    a = store.host_activity("C_SYN_NONE", 1, 2)
    assert a.days_with_proc == [] and a.new_starts.empty and a.n_starts == 0


def test_invalid_arguments(store):
    with pytest.raises(ValueError):
        store.host_activity("C_SYN_X", 2, 1)
    with pytest.raises(ValueError):
        store.host_activity("C_SYN_X", 1, 2, spread_k=7)


def test_relative_clock_boundaries():
    c = relative_clock(pd.Series([1, 86400, 86401]))
    assert list(c["day"]) == [1, 1, 2]
    assert list(c["clock"]) == ["00:00:00", "23:59:59", "00:00:00"]


def test_missing_inputs(tmp_path):
    assert len(missing_inputs(tmp_path)) == 4


def test_user_destinations_rank_hosts_by_new_processes(store):
    d = store.user_destinations("U_SYN_1@D", D2 + 1)               # hour 0 of day 2
    assert list(d["dst_comp"]) == ["C_SYN_X", "C_SYN_Y"]           # X had a logon followed by a new process
    assert list(d["n_logons_new"]) == [1, 0]
    assert store.user_destinations("U_SYN_1@D", D2 + 3601).empty   # hour 1: no logons
    assert store.user_destinations("U_SYN_3@D", D2 + 1).empty      # its logon was on day 1, not this hour


def test_resolve_context_for_user_and_host_alerts(store):
    assert resolve_context(store, "user", "U_SYN_1@D", D2 + 1) == ("C_SYN_X", ["C_SYN_X", "C_SYN_Y"], 2)
    assert resolve_context(store, "user", "U_SYN_9@D", D2 + 1) == (None, [], 2)
    assert resolve_context(store, "host", "C_SYN_Y", D1 + 86400) == ("C_SYN_Y", ["C_SYN_Y"], 1)
    with pytest.raises(ValueError):
        resolve_context(store, "process", "P_A", D2 + 1)
