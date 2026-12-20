"""Tests for dashboard/process_data.py on a small invented fixture (not LANL data). Nothing after the clock (`now`)
may show: the period stops at t_hi <= now, counts of hosts stop at now, logons wait for their 10-min window."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import duckdb
import pandas as pd

from dashboard.process_data import ProcessStore, missing_inputs, relative_clock, resolve_context, tv6_root

D1 = 0          # day 1 covers seconds 1..86400
D2 = 86400      # day 2 covers seconds 86401..172800
END2 = 2 * 86400  # the clock at the end of day 2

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
    (D2 + 5000, "C_SYN_Y", "C_SYN_Y$@D", "P_A", "machine"),     # P_A reaches a second host, later
]
FLAGS = [  # comp, proc, first_time, first_day, host_first_day, host_age_days, n_hosts_new_24h
    ("C_SYN_X", "P_C", D1 + 500, 1, 1, 0, 1),
    ("C_SYN_X", "P_Z", D1 + 600, 1, 1, 0, 1),
    ("C_SYN_X", "P_D", D2 + 30, 2, 1, 5, 3),
    ("C_SYN_X", "P_A", D2 + 1000, 2, 1, 5, 1),
    ("C_SYN_X", "P_B", D2 + 3600, 2, 1, 5, 150),
    ("C_SYN_Y", "P_Y", D2 + 1000, 2, 2, 5, 1),
    ("C_SYN_Y", "P_A", D2 + 5000, 2, 2, 5, 2),
]
LOGONS = [  # time, src_user, src_comp, dst_comp, n_new_mature_10m
    (D1 + 86350, "U_SYN_3@D", "C_SYN_S3", "C_SYN_X", 1),        # day 1, 80 s before P_D
    (D2 + 300, "U_SYN_2@D", "C_SYN_S2", "C_SYN_X", 0),          # 700 s before P_A: outside the window
    (D2 + 400, "U_SYN_1@D", "C_SYN_S1", "C_SYN_X", 1),          # exactly 600 s before P_A: inside
    (D2 + 900, "U_SYN_4@D", "C_SYN_S4", "C_SYN_Y", 1),          # other host
    (D2 + 500, "U_SYN_1@D", "C_SYN_S1", "C_SYN_Y", 0),          # same account, same hour, nothing new after
    (D2 + 3500, "U_SYN_1@D", "C_SYN_S1", "C_SYN_Y", 1),         # last 10 min of the hour: window ends after it
]


def _write(con, df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    con.register("tmp_df", df)
    con.execute(f"COPY (SELECT * FROM tmp_df) TO '{path}' (FORMAT parquet)")
    con.unregister("tmp_df")


def make_store(tmp_path: Path, first_runs: bool = True) -> ProcessStore:
    """The invented tables under tmp_path, as the pipeline writes them. first_runs: also account_first_run, as
    pipeline/run_account_first_run.py builds it (pipeline/curated/proc_03_account_first_run.sql)."""
    con = duckdb.connect()
    proc = pd.DataFrame(PROC, columns=["time", "comp", "user", "proc", "acct_kind"])
    proc["day"] = (proc["time"] - 1) // 86400 + 1
    for day, part in proc.groupby("day"):
        _write(con, part.drop(columns="day"), tmp_path / "clean" / "proc" / f"day={day}" / "data_0.parquet")
    if first_runs:
        con.execute("CREATE VIEW proc_clean AS SELECT * FROM read_parquet("
                    f"'{tmp_path / 'clean' / 'proc' / 'day=*' / 'data_0.parquet'}', hive_partitioning=true)")
        sql = Path(__file__).resolve().parents[1] / "pipeline" / "curated" / "proc_03_account_first_run.sql"
        sql = sql.read_text()
        _write(con, con.execute(sql).df(), tmp_path / "curated" / "tv6" / "account_first_run.parquet")
    _write(con, pd.DataFrame(FLAGS, columns=["comp", "proc", "first_time", "first_day", "host_first_day",
                                             "host_age_days", "n_hosts_new_24h"]),
           tmp_path / "curated" / "tv6" / "proc_new_flags.parquet")
    lg = pd.DataFrame(LOGONS, columns=["time", "src_user", "src_comp", "dst_comp", "n_new_mature_10m"])
    lg["n_new_lt10_10m"] = lg["n_new_mature_10m"]
    lg["n_new_lt50_10m"] = lg["n_new_lt100_10m"] = lg["n_new_lt500_10m"] = lg["n_new_mature_10m"]
    lg["day"] = (lg["time"] - 1) // 86400 + 1
    for day, part in lg.groupby("day"):
        _write(con, part.drop(columns="day"),
               tmp_path / "curated" / "tv6" / "logon_proc" / f"day={day}" / "data_0.parquet")
    return ProcessStore(tmp_path)


class ProcessDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.store = make_store(Path(cls._dir.name))

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls._dir.cleanup()

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))     # an empty folder

    def test_new_processes_are_categorised_and_linked_to_the_last_logon(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, END2)
        ns = a.new_starts.set_index("proc")
        assert list(a.new_starts["proc"]) == ["P_D", "P_A", "P_B"]          # chronological, day 2 only
        assert ns.loc["P_A", "category"] == "local"
        assert ns.loc["P_B", "category"] == "widespread"                   # 150 hosts >= 100
        assert ns.loc["P_A", "hosts_by_now"] == 2                          # X, then Y at D2 + 5000
        # window is inclusive: the logon exactly 600 s before counts, the one 700 s before does not
        assert ns.loc["P_A", "logon_users"] == "U_SYN_1@D"
        assert ns.loc["P_A", "secs_after_logon"] == 600
        assert ns.loc["P_A", "n_logons_before"] == 1
        # a logon just before midnight is still linked to a process just after it
        assert ns.loc["P_D", "logon_sources"] == "C_SYN_S3"
        assert ns.loc["P_D", "secs_after_logon"] == 80
        assert pd.isna(ns.loc["P_B", "logon_time"]) and ns.loc["P_B", "n_logons_before"] == 0


    def test_same_second_accounts_are_merged_into_one_row(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, END2)
        rows = a.new_starts[a.new_starts["proc"] == "P_A"]
        assert len(rows) == 1
        assert rows.iloc[0]["accounts"] == "C_SYN_X$@D, U_SYN_1@D"


    def test_warmup_day_range_and_coverage(self):
        a = self.store.host_activity("C_SYN_X", 1, 3 * 86400)
        assert a.new_starts.set_index("proc").loc["P_C", "category"] == "warmup"
        assert a.days_with_proc == [1, 2]                                  # day 3 has no data: unknown, not quiet
        assert a.n_starts == 8 and a.n_procs == 5


    def test_other_hosts_do_not_leak_in(self):
        a = self.store.host_activity("C_SYN_X", 1, END2)
        assert "P_Y" not in set(a.new_starts["proc"])
        assert set(a.logons_new["src_user"]) == {"U_SYN_3@D", "U_SYN_1@D"}  # only logons followed by a new process
        assert a.n_logons_in == 3


    def test_host_without_data(self):
        a = self.store.host_activity("C_SYN_NONE", 1, END2)
        assert a.days_with_proc == [] and a.new_starts.empty and a.n_starts == 0


    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            self.store.host_activity("C_SYN_X", D2 + 1, D1 + 5)
        with self.assertRaises(ValueError):
            self.store.host_activity("C_SYN_X", 1, END2, spread_k=7)
        with self.assertRaises(ValueError):                                   # the period may not end after the clock
            self.store.host_activity("C_SYN_X", 1, D2 + 100, now=D2 + 50)


    def test_relative_clock_boundaries(self):
        c = relative_clock(pd.Series([1, 86400, 86401]))
        assert list(c["day"]) == [1, 1, 2]
        assert list(c["clock"]) == ["00:00:00", "23:59:59", "00:00:00"]


    def test_missing_inputs(self):
        assert len(missing_inputs(self.tmp)) == 3


    def test_user_destinations_rank_hosts_by_new_processes(self):
        d = self.store.user_destinations("U_SYN_1@D", D2 + 1, D2 + 3600)    # hour 0 of day 2, known at its end
        assert list(d["dst_comp"]) == ["C_SYN_X", "C_SYN_Y"]           # X had a logon followed by a new process
        # Y's logon at D2 + 3500 has a new process too, but its window ends after the hour (the alert): not counted yet
        assert list(d["n_logons_new"]) == [1, 0] and list(d["n_logons"]) == [1, 2]
        assert self.store.user_destinations("U_SYN_1@D", D2 + 3601, D2 + 7200).empty   # hour 1: no logons
        assert self.store.user_destinations("U_SYN_3@D", D2 + 1, D2 + 3600).empty      # its logon was on day 1

    def test_user_destinations_over_v4_days(self):
        """V4's days for a user profile: every day of the period, cut at the clock."""
        d = self.store.user_destinations("U_SYN_1@D", D2 + 1, END2)          # all of day 2: Y's window has ended
        assert list(d["dst_comp"]) == ["C_SYN_Y", "C_SYN_X"]                # one each followed: more logons first
        assert list(d["n_logons_new"]) == [1, 1]
        assert list(self.store.user_destinations("U_SYN_3@D", 1, END2)["dst_comp"]) == ["C_SYN_X"]   # days 1-2
        with self.assertRaises(ValueError):                                 # nothing after the clock
            self.store.user_destinations("U_SYN_1@D", D2 + 1, END2, now=D2 + 100)

    def test_busy_hosts_come_last(self):
        """A shared server takes so many logons from every account that a new process there cannot be tied to one: it
        comes last, though more of this account's logons there were followed by a new process."""
        others = [(D2 + 10 + 25 * i, f"U_SYN_O{i}@D", "C_SYN_O", "C_SYN_B", 0) for i in range(121)]
        mine = [(D2 + 700, "U_SYN_1@D", "C_SYN_S1", "C_SYN_B", 2), (D2 + 800, "U_SYN_1@D", "C_SYN_S1", "C_SYN_B", 1)]
        with mock.patch(f"{__name__}.LOGONS", LOGONS + others + mine):
            store = make_store(self.tmp)
        try:
            d = store.user_destinations("U_SYN_1@D", D2 + 1, D2 + 3600).set_index("dst_comp")
            assert list(d.index) == ["C_SYN_X", "C_SYN_Y", "C_SYN_B"]        # B has the most followed: 2
            assert list(d["n_logons_new"]) == [1, 0, 2] and list(d["busy"]) == [False, False, True]
            assert d.loc["C_SYN_B", "logons_per_10min"] == 20.5               # 123 logons, all accounts, in 6 windows
            assert resolve_context(store, "user", "U_SYN_1@D", D2 + 1)[0] == "C_SYN_X"
            # over the whole of day 2 the same logons are 123 in 144 windows: not busy, back on top
            assert store.user_destinations("U_SYN_1@D", D2 + 1, END2)["dst_comp"].iloc[0] == "C_SYN_B"
        finally:
            store.con.close()

    def test_data_folder_is_the_teams_unless_lanl_data_is_set(self):
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("LANL_DATA", None)
        os.environ["LANL_OUT"] = str(self.tmp / "team")
        assert tv6_root() == (self.tmp / "team").resolve()                   # the folder V2 and V4 read
        os.environ["LANL_DATA"] = str(self.tmp / "copy")
        assert tv6_root() == (self.tmp / "copy").resolve()
        os.environ.pop("LANL_DATA")
        os.environ.pop("LANL_OUT")
        assert tv6_root() == Path("data").resolve()                         # as dashboard/lanl_data.py

    def test_an_account_new_here_right_after_its_own_logon(self):
        """U_SYN_1 ran its first program on X (P_A, D2 + 1000) exactly 600 s after it logged on to X: the window is
        inclusive. X has had process data since day 1, so on day 2 it is in warm-up."""
        f = self.store.host_activity("C_SYN_X", D2 + 1, END2).account_firsts
        assert len(f) == 1
        r = f.iloc[0]
        assert (r["account"], r["time"], r["logon_time"]) == ("U_SYN_1@D", D2 + 1000, D2 + 400)
        assert r["secs_after_logon"] == 600
        assert (r["logon_sources"], r["procs"], r["host_age_days"], r["category"]) == ("C_SYN_S1", "P_A", 1, "warmup")
        assert (r["day"], r["clock"]) == (2, "00:16:39")
        assert self.store.host_activity("C_SYN_X", D2 + 1, D2 + 999).account_firsts.empty   # not before its time
        assert self.store.host_activity("C_SYN_Y", D2 + 1, END2).account_firsts.empty      # only machine accounts
        by_account = self.store.account_firsts("U_SYN_1@D", 1, END2)
        assert list(by_account["comp"]) == ["C_SYN_X"]
        with self.assertRaises(ValueError):                                 # nothing after the clock
            self.store.account_firsts("U_SYN_1@D", 1, END2, now=D2)

    def test_accounts_new_here_need_their_own_logon_in_the_window(self):
        """On W (process data since day 1, so day 5 is past warm-up): U_SYN_5 logged on 300 s before its first program,
        U_SYN_6 700 s before (outside the window), U_SYN_7 not at all (another account's logon does not count);
        U_SYN_5's later programs are not first ones."""
        d5 = 4 * 86400
        proc = [(D1 + 100, "C_SYN_W", "C_SYN_W$@D", "P_W", "machine"),
                (d5 + 1000, "C_SYN_W", "U_SYN_5@D", "P_W", "user"), (d5 + 1000, "C_SYN_W", "U_SYN_5@D", "P_V", "user"),
                (d5 + 2000, "C_SYN_W", "U_SYN_6@D", "P_W", "user"), (d5 + 3000, "C_SYN_W", "U_SYN_7@D", "P_W", "user"),
                (d5 + 4000, "C_SYN_W", "U_SYN_5@D", "P_U", "user")]
        flags = [("C_SYN_W", "P_W", D1 + 100, 1, 1, 0, 1), ("C_SYN_W", "P_V", d5 + 1000, 5, 1, 4, 1),
                 ("C_SYN_W", "P_U", d5 + 4000, 5, 1, 4, 1)]
        logons = [(d5 + 700, "U_SYN_5@D", "C_SYN_S5", "C_SYN_W", 1),
                  (d5 + 700, "U_SYN_5@D", "C_SYN_S6", "C_SYN_W", 1),
                  (d5 + 1300, "U_SYN_6@D", "C_SYN_S5", "C_SYN_W", 0),
                  (d5 + 2900, "U_SYN_5@D", "C_SYN_S5", "C_SYN_W", 0)]
        with mock.patch(f"{__name__}.PROC", PROC + proc), mock.patch(f"{__name__}.FLAGS", FLAGS + flags), \
                mock.patch(f"{__name__}.LOGONS", LOGONS + logons):
            store = make_store(self.tmp)
        try:
            f = store.host_activity("C_SYN_W", d5 + 1, d5 + 86400).account_firsts
            assert list(f["account"]) == ["U_SYN_5@D"] and f.iloc[0]["category"] == "account"
            assert f.iloc[0]["host_age_days"] == 4 and f.iloc[0]["secs_after_logon"] == 300
            assert f.iloc[0]["logon_sources"] == "C_SYN_S5, C_SYN_S6"        # two logons in that second
            assert f.iloc[0]["procs"] == "P_V, P_W"                          # its programs in that second
            assert store.account_firsts("U_SYN_7@D", 1, d5 + 86400).empty
        finally:
            store.con.close()

    def test_without_the_first_run_table_the_rest_still_works(self):
        store = make_store(self.tmp, first_runs=False)
        try:
            assert not store.has_account_firsts and missing_inputs(self.tmp) == []
            a = store.host_activity("C_SYN_X", D2 + 1, END2)
            assert a.account_firsts is None and list(a.new_starts["proc"]) == ["P_D", "P_A", "P_B"]
            assert store.account_firsts("U_SYN_1@D", 1, END2) is None
        finally:
            store.con.close()

    def test_resolve_context_for_user_and_host_alerts(self):
        assert resolve_context(self.store, "user", "U_SYN_1@D", D2 + 1) == ("C_SYN_X", ["C_SYN_X", "C_SYN_Y"], 2)
        assert resolve_context(self.store, "user", "U_SYN_9@D", D2 + 1) == (None, [], 2)
        assert resolve_context(self.store, "host", "C_SYN_Y", D1 + 86400) == ("C_SYN_Y", ["C_SYN_Y"], 1)
        with self.assertRaises(ValueError):
            resolve_context(self.store, "process", "P_A", D2 + 1)


    def test_period_stops_at_the_clock(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000)
        assert list(a.new_starts["proc"]) == ["P_D", "P_A"]               # P_B starts at D2 + 3600: not known yet
        assert a.n_starts == 4 and a.days_with_proc == [2]
        assert a.new_starts.set_index("proc").loc["P_A", "hosts_by_now"] == 1   # Y runs it only at D2 + 5000
        later = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 2000, now=END2)
        assert later.new_starts.set_index("proc").loc["P_A", "hosts_by_now"] == 2
        assert (a.start_day, a.end_day) == (2, 2)


    def test_logons_wait_for_their_window(self):
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 900)
        # the logon at D2 + 400 is followed by a new process, but its window ends at D2 + 1000
        assert a.logons_new.empty and a.n_logons_in == 2 and a.n_logons_done == 1
        a = self.store.host_activity("C_SYN_X", D2 + 1, D2 + 1000)
        assert list(a.logons_new["src_user"]) == ["U_SYN_1@D"] and a.n_logons_done == 2


if __name__ == "__main__":
    unittest.main()
