"""V6 on a tiny synthetic network: the data layer, with the team's spread tree (analysis/spread.py) and V5's alert
(dashboard/spread_data.py), and the view opened from an alert as the shell opens it (Streamlit's AppTest). Both come
from main; until this branch is merged there, these tests are skipped."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import duckdb
import pandas as pd

try:
    import analysis.spread  # noqa: F401
    import dashboard.clock  # noqa: F401
    import dashboard.spread_data  # noqa: F401
except ImportError as exc:   # on this branch alone
    raise unittest.SkipTest(f"{exc.name} is on main") from exc

from streamlit.testing.v1 import AppTest  # noqa: E402

from analysis.spread import REMOTE_LOGON_SQL, spread_tree  # noqa: E402
from dashboard.investigation import InvestigationContext  # noqa: E402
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


class GroupDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.roots = _write(Path(cls._dir.name) / "data", Path(cls._dir.name) / "out")
        cls.store = GroupStore(*cls.roots)

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls._dir.cleanup()

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))     # an empty folder

    def test_missing_inputs_listed(self):
        assert set(missing_inputs(self.tmp, self.tmp)) == {str(self.tmp / p) for p in (
            "curated/tv6/b4/host_group.parquet", "curated/tv6/b4/group_summary.parquet",
            "curated/tv6/b4/b4_summary.json", "curated/tv6/logon_proc",
            "curated/tv6/proc_new_flags.parquet", "analysis/spread/remote_logon.parquet")}
        assert "<LANL_OUT>/analysis/spread/remote_logon.parquet" in missing_inputs(self.tmp, None)
        with self.assertRaises(FileNotFoundError):
            GroupStore(self.tmp, self.tmp)


    def test_host_seed_follows_new_edges_and_maps_groups(self):
        sp = self.store.spread("host", "S", T_ALERT, RAISED)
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


    def test_tree_is_the_team_tree(self):
        """V6 shows exactly the hosts of analysis/spread.py's tree, the one V5 draws."""
        con = duckdb.connect()
        con.execute(f"CREATE VIEW remote_logon AS SELECT * FROM "
                    f"read_parquet('{self.roots[1] / 'analysis' / 'spread' / 'remote_logon.parquet'}')")
        for seed_type, seed in (("host", "S"), ("user", "u1")):
            for now in (RAISED, LATER):
                nodes, _ = spread_tree(con, seed_type, seed, START, t_end=now)
                team = nodes[nodes["hop"] > 0][["host", "hop", "t_reached"]].sort_values("host")
                v6 = self.store.spread(seed_type, seed, T_ALERT, now).hosts[["host", "hop", "t"]].sort_values("host")
                assert team["host"].tolist() == v6["host"].tolist()
                assert team["hop"].tolist() == v6["hop"].tolist() and team["t_reached"].tolist() == v6["t"].tolist()


    def test_look_back_is_24h_and_the_clock_cuts_the_tree(self):
        sp = self.store.spread("host", "S", T_ALERT, RAISED)
        assert sp.t0 == START == T_ALERT - 24 * H
        assert "Y" not in set(sp.hosts["host"])                            # after the clock: not known yet
        later = self.store.spread("host", "S", T_ALERT, LATER)
        assert set(later.hosts["host"]) == {"A", "B", "C", "D", "Y"}       # E stays out: outside the window
        assert later.hosts.set_index("host").loc["Y", "column"] == UNGROUPED   # not in the map


    def test_account_seed_starts_from_the_account(self):
        sp = self.store.spread("user", "u1", T_ALERT, RAISED)
        h = sp.hosts.set_index("host")
        # every remote logon by u1 is hop 1, from any host (M from K); u2's logon from the same host S is not
        assert sorted(h.index) == ["A", "B", "D", "M"]
        assert h.loc["M", "hop"] == 1 and h.loc["M", "via_host"] == "K"
        assert h.loc["D", "hop"] == 2
        assert sp.seed_type == "user" and "u2" not in sp.accounts


    def test_group_table_ranks_groups_first(self):
        gt = group_table(self.store.spread("host", "S", T_ALERT, RAISED), self.store.group_summary)
        assert gt["column"].tolist() == ["G001", "G002", SERVERS]
        g1 = gt.iloc[0]
        assert (g1["hosts_in_group"], g1["hosts_reached"], g1["share_reached"]) == (5, 2, 0.4)
        assert (g1["reached_with_proc_data"], g1["reached_new_process"]) == (1, 1)
        assert gt["cumulative_hosts_to_isolate"].tolist()[:2] == [5, 12]
        assert pd.isna(gt.iloc[2]["hosts_in_group"])                      # servers are not one isolatable unit


    def test_no_logons_from_the_seed(self):
        sp = self.store.spread("host", "NOBODY", T_ALERT, LATER)
        assert sp.hosts.empty and sp.matrix.empty and sp.columns == []


    def test_empty_spread_and_unknown_hosts(self):
        hg = pd.DataFrame({"host": ["A"], "role": ["workstation"], "kind": ["group"], "group_id": ["G001"],
                           "group_size": [5]})
        sp = assemble("S", 1, pd.DataFrame(columns=["host", "t", "hop", "via_user", "via_host"]), hg)
        assert sp.columns == [] and sp.matrix.empty
        sp = assemble("S", 1, pd.DataFrame({"host": ["Z"], "t": [5], "hop": [1], "via_user": ["u"], "via_host": ["S"]}), hg)
        assert sp.columns == [UNGROUPED]                                  # a host missing from the map is ungrouped


    def test_evidence_defaults_to_conservative_map(self):
        ev = evidence(self.store.summary)
        assert ev["map"].unique().tolist() == ["days 31-58"] and ev.iloc[0]["hit_rate"] == 0.37


    def test_new_process_flag_waits_for_the_window(self):
        """A host reached less than 10 min before the clock has no new-process flag yet: what starts after the logon is
        not known."""
        soon = self.store.spread("host", "S", T_ALERT, T0 + 2 * H + 300)
        assert pd.isna(soon.hosts.set_index("host").loc["A", "new_proc"])
        done = self.store.spread("host", "S", T_ALERT, T0 + 2 * H + 600)          # the window has just ended
        assert done.hosts.set_index("host").loc["A", "new_proc"] == True    # noqa: E712


def _v6_page():
    from dashboard.views import host_groups
    host_groups.render()


class V6FromTheAlertQueueTests(unittest.TestCase):
    """V6 as the shell opens it, with an alert from the queue in session state (TV5's InvestigationContext)."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.data, cls.out = _write(Path(cls._dir.name) / "data", Path(cls._dir.name) / "out")

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"LANL_DATA": str(self.data), "LANL_OUT": str(self.out)}))

    def _run(self, clock_value, ctx=InvestigationContext("host", "S", T_ALERT)):
        at = AppTest.from_function(_v6_page, default_timeout=30)
        at.session_state["investigation_context"] = ctx
        at.session_state["clock_value"] = clock_value
        return at.run()

    def test_nothing_before_the_alert_is_raised(self):
        at = self._run(RAISED - H)
        assert not at.exception
        assert any("No alert on S yet" in i.value for i in at.info)

    def test_the_alerts_spread_as_known_at_the_clock(self):
        at = self._run(RAISED)
        assert not at.exception and at.toggle(key="v6_use_ctx").value
        assert any("the spread from S had reached 4 hosts" in m.value for m in at.markdown)
        assert any("Alert from the alert queue on host **S**" in c.value for c in at.caption)
        at.session_state["clock_value"] = LATER                       # Live follows the clock forward...
        at.run()
        assert any("had reached 5 hosts" in m.value for m in at.markdown)
        at.session_state["clock_value"] = RAISED                      # ...and back: nothing after it shows
        at.run()
        assert any("had reached 4 hosts" in m.value for m in at.markdown)

    def test_when_the_alert_was_raised_keeps_that_moment(self):
        at = self._run(LATER)
        at.radio(key="v6_ctx_show").set_value("When the alert was raised").run()
        assert any("had reached 4 hosts" in m.value for m in at.markdown)

    def test_an_account_alert(self):
        at = self._run(RAISED, InvestigationContext("user", "u1", T_ALERT))
        assert not at.exception
        assert any("the spread from account u1 had reached 4 hosts" in m.value for m in at.markdown)

    def test_missing_spread_input_reports_required_file(self):
        os.environ.pop("LANL_OUT")
        # LANL_OUT is optional: the resolver now falls back to repo/data. Isolate
        # this missing-input case from whatever data exists on a developer's machine.
        with mock.patch("dashboard.views.host_groups.data_root", return_value=self.out / "missing"):
            at = self._run(RAISED)
        assert not at.exception
        assert any("Missing inputs:" in e.value and "remote_logon.parquet" in e.value for e in at.error)


if __name__ == "__main__":
    unittest.main()
