"""Check the closed-loop SOC replay and its inputs on an invented world. Run from the repo root:
python -m unittest tests.test_soc_replay

Red team account U_RT steps from source host C_RT on day 6 (RT1), U_RT2 from C_RT later that day (RT2), and U_RT
again on day 8 (RT3). The account alert on RT1's hour is confirmed an hour later: U_RT is reset for an hour and C_RT
isolated for a day, so RT2 and RT3 never happen. U_RT3 stepped from C_RT an hour before RT1 (RT4) and is alerted on
day 7: it is reset, but C_RT, cleaned since, is not isolated again. Background accounts and hosts score the same
every day; days 1-3 are the warm-up, with no alert.
"""
import tempfile
import unittest
from pathlib import Path

import duckdb
import pandas as pd

from analysis import soc_inputs
from dashboard import soc_replay as sr
from dashboard import soc_state as soc

D, H = 86400, 3600


def at(day, hour, sec):
    return (day - 1) * D + hour * H + sec


LOGONS = [  # time, src_user, src_comp, dst_comp
    (at(6, 2, 100), "U_RT", "C_RT", "C_T1"),    # RT1, confirmed
    (at(6, 5, 100), "U_RT2", "C_RT", "C_T2"),   # RT2, from the isolated host
    (at(8, 3, 100), "U_RT", "C_RT", "C_T1"),    # RT3, by the reset account after recovery: eradicated
    (at(6, 4, 10), "U_RT", "C_W1", "C_T2"),     # B1, by the account while reset
    (at(6, 6, 10), "U_RT", "C_W1", "C_T2"),     # B2, account back
    (at(6, 10, 10), "U_X", "C_W2", "C_RT"),     # B3, to the isolated host
    (at(6, 9, 10), "U_X", "C_RT", "C_W2"),      # B5, from the isolated host
    (at(8, 3, 200), "U_X", "C_RT", "C_W2"),     # B4, host back
    (at(6, 1, 100), "U_RT3", "C_RT", "C_T2"),   # RT4, before C_RT is cleaned
    (at(7, 5, 10), "U_RT3", "C_W1", "C_T1"),    # B6, U_RT3's alert hour
] + [(at(d, 10, 50), "U_BG1", "C_W1", "C_W2") for d in range(1, 13)]
RED_TEAM = LOGONS[:3] + LOGONS[8:9]
BLOCKED = {0: False, 1: True, 2: True, 3: True, 4: False, 5: True, 6: True, 7: False, 8: False, 9: False}


def score_tables():
    """Per day: account U_BG1 5, U_BG2 3, U_BG3 2 and host C_W1 5, C_W2 3 at 10:00. With budget 1 a day the
    threshold is 5, with 2 it is 3. U_RT and C_RT score 9 in the hours of their logons."""
    ud, uh, hd, hh = [], [], [], []
    for d in range(1, 13):
        for user, s in (("U_BG1", 5.0), ("U_BG2", 3.0), ("U_BG3", 2.0)):
            ud.append((user, d, s))
            uh.append((user, d, 10, s))
        for host, s in (("C_W1", 5.0), ("C_W2", 3.0)):
            hd.append((host, d, s))
            hh.append((host, d, 10, s))
    ud += [("U_RT", 6, 9.0), ("U_RT", 8, 9.0), ("U_RT3", 7, 9.0)]
    uh += [("U_RT", 6, 2, 9.0), ("U_RT", 8, 3, 9.0), ("U_RT3", 7, 5, 9.0)]
    hd += [("C_RT", 6, 9.0), ("C_RT", 8, 9.0)]
    hh += [("C_RT", 6, 5, 9.0), ("C_RT", 6, 9, 9.0), ("C_RT", 8, 3, 9.0)]
    return {"alerts_user_day": pd.DataFrame(ud, columns=["user_id", "day", "score_full"]),
            "alerts_user_hour": pd.DataFrame(uh, columns=["user_id", "day", "hour_of_day", "score_full"]),
            "alerts_host_day": pd.DataFrame(hd, columns=["src_comp", "day", "score_host_q3"]),
            "alerts_host_hour": pd.DataFrame(hh, columns=["src_comp", "day", "hour_of_day", "score_host_q3"])}


class InventedWorld(unittest.TestCase):
    """The inputs built from LOGONS, and the automatic team's run at budget 1."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        (cls.root / "tv4").mkdir()
        for name, df in score_tables().items():
            df.to_parquet(cls.root / "tv4" / f"{name}.parquet")
        logons = pd.DataFrame(LOGONS, columns=soc.EVENT_KEY)
        (cls.root / sr.REMOTE_LOGON).parent.mkdir(parents=True)
        logons.to_parquet(cls.root / sr.REMOTE_LOGON)
        cls.red_team = pd.DataFrame(RED_TEAM, columns=soc.EVENT_KEY)
        cls.con = duckdb.connect()
        cls.con.register("remote_logon", logons)
        cls.con.register("redteam", cls.red_team.rename(columns={"src_user": "user"}))
        soc_inputs.build(cls.con, cls.root / sr.SOC_DIR)
        cls.inputs = sr.load_inputs(cls.root)
        cls.soc_run = sr.replay(cls.inputs, ((0, 1),))

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()


class SocReplayTests(InventedWorld):

    def test_inputs_hold_the_logons_that_can_be_blocked(self):
        touch = self.inputs.touch
        self.assertEqual(len(touch), 10)  # every logon but the background ones
        self.assertEqual(int(touch["is_rt"].sum()), 4)
        eh = self.inputs.entity_hours.set_index(["role", "entity", "hour_bin"])["n"]
        self.assertEqual(eh[("src_comp", "C_RT", (8 - 1) * 24 + 3)], 2)
        self.assertEqual(eh[("src_user", "U_RT", (6 - 1) * 24 + 2)], 1)
        self.assertEqual(self.inputs.queues[1][1], "src_comp")

    def test_confirmed_attack_is_contained(self):
        a = self.soc_run.alerts.set_index(["kind", "entity", "day"])
        rt = a.loc[("account", "U_RT", 6)]
        self.assertEqual((rt["raised_at"], rt["verdict_at"], rt["verdict"]), (at(6, 3, 0), at(6, 4, 0), soc.MALICIOUS))
        actions = self.soc_run.actions[self.soc_run.actions["alert_id"] == rt["alert_id"]]
        self.assertEqual(sorted(zip(actions["kind"], actions["target"], actions["end_at"] - actions["start_at"])),
                         [(soc.ISOLATE_HOST, "C_RT", D), (soc.RESET_ACCOUNT, "U_RT", H)])
        self.assertEqual(sorted(self.soc_run.confirmed["time"]), [at(6, 1, 100), at(6, 2, 100)])
        self.assertEqual(sorted(self.soc_run.eradicated["time"]), [at(6, 5, 100), at(8, 3, 100)])

    def test_no_alert_in_the_warm_up(self):
        self.assertEqual(self.soc_run.alerts["day"].min(), 4)

    def test_foothold_found_late_is_not_cut_off_again(self):
        a = self.soc_run.alerts.set_index(["kind", "entity", "day"])
        rt3 = a.loc[("account", "U_RT3", 7)]
        self.assertEqual(rt3["verdict"], soc.MALICIOUS)
        actions = self.soc_run.actions[self.soc_run.actions["alert_id"] == rt3["alert_id"]]
        self.assertEqual(list(zip(actions["kind"], actions["target"])), [(soc.RESET_ACCOUNT, "U_RT3")])

    def test_alert_does_not_fire_when_its_logons_were_blocked(self):
        a = self.soc_run.alerts
        self.assertFalse(((a["entity"] == "C_RT") & (a["day"] == 6)).any())  # hours 5 and 9: all blocked
        self.assertFalse(((a["entity"] == "U_RT") & (a["day"] == 8)).any())  # only RT3, eradicated
        c_rt = a[(a["entity"] == "C_RT") & (a["day"] == 8)].iloc[0]  # B4 still happens
        self.assertEqual(c_rt["verdict"], soc.MALICIOUS)  # RT1 is in its 7 days
        self.assertTrue(self.soc_run.actions[self.soc_run.actions["alert_id"] == c_rt["alert_id"]].empty)  # nothing new

    def test_blocking_rules_agree_with_each_other_and_a_full_scan(self):
        kept = soc.drop_blocked(self.inputs.touch, self.soc_run)
        blocked = {i: i not in kept.index for i in range(len(self.inputs.touch))}
        by_time = {self.inputs.touch.at[i, "time"]: b for i, b in blocked.items()}
        self.assertEqual({i: by_time[LOGONS[i][0]] for i in BLOCKED}, BLOCKED)
        for check, passed, detail in soc_inputs.check_run(self.con, self.soc_run, self.inputs, self.red_team):
            self.assertTrue(passed, f"{check}: {detail}")

    def test_metrics(self):
        m = sr.metrics(self.soc_run, self.inputs)
        self.assertEqual({k: m[k] for k in ("rt_logons", "rt_logons_blocked", "rt_targets", "rt_targets_reached",
                                             "benign_blocked", "first_malicious_at")},
                         {"rt_logons": 4, "rt_logons_blocked": 2, "rt_targets": 2, "rt_targets_reached": 2,
                          "benign_blocked": 3, "first_malicious_at": at(6, 4, 0)})
        self.assertEqual(sr.metrics(self.soc_run, self.inputs, until=at(6, 4, 5))["alerts"], 5)  # days 4-5, RT1

    def test_budget_change_keeps_the_past(self):
        change = at(9, 0, 0)
        later = sr.replay(self.inputs, ((0, 1), (change, 2)))
        before = self.soc_run.alerts[self.soc_run.alerts["raised_at"] <= change]
        pd.testing.assert_frame_equal(later.alerts[later.alerts["raised_at"] <= change], before)
        bg2 = later.alerts.loc[later.alerts["entity"].isin(["U_BG2", "C_W2"]), "day"]
        self.assertEqual(sorted(bg2.unique()), [9, 10, 11, 12])
        self.assertEqual(later.run_id, "1/day, 2/day after day 9 00:00")

    def test_schedule_in_session_state(self):
        state = {}
        self.assertEqual(sr.schedule(state), sr.DEFAULT_SCHEDULE)
        sr.set_budget(state, 100, 50)
        self.assertEqual(state[sr.SCHEDULE_KEY], ((0, 20), (100, 50)))
        self.assertEqual((sr.budget_now(state, 99), sr.budget_now(state, 100)), (20, 50))
        sr.set_budget(state, 50, 20)  # clock moved back: the change after it is rewritten
        self.assertEqual(state[sr.SCHEDULE_KEY], ((0, 20),))
        self.assertEqual(sr.budget_at(((0, 20), (100, 50)), [99, 100, 101]).tolist(), [20, 20, 50])

    def test_current_run_is_cached_per_schedule(self):
        state = {sr.SCHEDULE_KEY: ((0, 1),), sr.MODE_KEY: soc.AUTO}
        run = sr.current_run(self.root, state)
        self.assertIs(sr.current_run(self.root, state), run)
        pd.testing.assert_frame_equal(run.alerts, self.soc_run.alerts)
        self.assertIsNone(sr.current_run(None, state))
        with tempfile.TemporaryDirectory() as empty:
            self.assertIsNone(sr.current_run(empty, state))
            self.assertEqual(len(sr.missing_inputs(empty)), 6)


class OnDutyTests(InventedWorld):
    """The analyst on duty decides: U_RT's alert at day 6 04:00, as the policy suggests, and, wrongly, host C_W1's
    alert at day 7 12:00, isolating C_W1."""

    def setUp(self):
        self.state = {sr.SCHEDULE_KEY: ((0, 1),)}
        run = sr.current_run(self.root, self.state)
        self.u_rt = run.alerts.set_index(["kind", "entity", "day"]).loc[("account", "U_RT", 6)]
        self.c_w1 = run.alerts.set_index(["kind", "entity", "day"]).loc[("host", "C_W1", 7)]

    def _row(self, kind, entity, day, alert):
        return {"kind": kind, "entity": entity, "day": day, "hour": int(alert["hour"])}

    def _decide_both(self):
        u_rt = self._row("account", "U_RT", 6, self.u_rt)
        targets = sr.suggested_targets(self.root, u_rt)
        self.assertEqual(targets, [(soc.RESET_ACCOUNT, "U_RT"), (soc.ISOLATE_HOST, "C_RT")])
        sr.decide(self.state, at(6, 4, 0), u_rt, soc.MALICIOUS, targets)
        sr.decide(self.state, at(7, 12, 0), self._row("host", "C_W1", 7, self.c_w1), soc.MALICIOUS,
                  [(soc.ISOLATE_HOST, "C_W1")])
        return sr.current_run(self.root, self.state)

    def test_alerts_wait_for_the_analyst(self):
        run = sr.current_run(self.root, self.state)
        self.assertEqual(run.mode, soc.MANUAL)
        self.assertTrue(run.actions.empty and run.confirmed.empty)
        self.assertEqual(set(soc.alerts_as_of(run, at(12, 24, 0))["status"]), {soc.OPEN})
        self.assertEqual(sr.metrics(run, self.inputs)["rt_logons_blocked"], 0)

    def test_decisions_contain_from_the_clock(self):
        run = self._decide_both()
        status = soc.alerts_as_of(run, at(7, 12, 0)).set_index(["entity", "day"])["status"]
        self.assertEqual((status[("U_RT", 6)], status[("C_W1", 7)]), (soc.MALICIOUS, soc.MALICIOUS))
        self.assertEqual(soc.alerts_as_of(run, at(7, 11, 0)).set_index(["entity", "day"])["status"][("C_W1", 7)],
                         soc.OPEN)
        acts = run.actions
        self.assertEqual(sorted(zip(acts["target"], acts["start_at"], acts["end_at"] - acts["start_at"])),
                         [("C_RT", at(6, 4, 0), D), ("C_W1", at(7, 12, 0), D), ("U_RT", at(6, 4, 0), H)])
        self.assertEqual(sorted(run.confirmed["time"]), [at(6, 2, 100), at(7, 10, 50)])  # alert-hour logons
        a = run.alerts
        self.assertFalse(((a["entity"] == "C_RT") & (a["day"] == 6)).any())
        self.assertFalse(((a["entity"] == "C_W1") & (a["day"] == 8)).any())  # C_W1 isolated all that hour

    def test_scorecard_counts_logons_outside_touch(self):
        self._decide_both()
        card = sr.scorecard(self.root, self.state, at(9, 0, 0)).set_index("who")
        you = card.loc["you"]
        self.assertEqual((you["rt_logons_blocked"], you["benign_blocked"]), (2, 4))  # B1, B3, B5 + C_W1's day 8
        self.assertEqual(you["alerts_open"], you["alerts"] - 2)
        self.assertEqual(card.loc["automatic team", "alerts_open"], 0)

    def test_moving_the_clock_back_rewrites_later_decisions(self):
        self._decide_both()
        sr.set_budget(self.state, at(7, 0, 0), 1)
        self.assertEqual([d[0] for d in sr.decisions(self.state)], [at(6, 4, 0)])

    def test_decide_refuses(self):
        u_rt = self._row("account", "U_RT", 6, self.u_rt)
        with self.assertRaisesRegex(ValueError, "not been raised"):
            sr.decide(self.state, at(6, 2, 0), u_rt, soc.BENIGN)
        with self.assertRaisesRegex(ValueError, "no action"):
            sr.decide(self.state, at(6, 4, 0), u_rt, soc.BENIGN, [(soc.RESET_ACCOUNT, "U_RT")])
        sr.decide(self.state, at(6, 4, 0), u_rt, soc.BENIGN)
        with self.assertRaisesRegex(ValueError, "decided already"):
            sr.decide(self.state, at(6, 5, 0), u_rt, soc.MALICIOUS)


if __name__ == "__main__":
    unittest.main()
