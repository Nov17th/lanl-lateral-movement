"""Check the reader of the closed-loop SOC replay on the invented run. Run from the repo root:
python -m unittest tests.test_soc_state"""
import unittest

import pandas as pd

from dashboard import soc_state as soc

D2 = 86400


class SocStateTests(unittest.TestCase):
    def setUp(self):
        self.run = soc.synthetic_run()

    def test_alert_status_follows_the_clock(self):
        self.assertTrue(soc.alerts_as_of(self.run, D2 + 3599).empty)
        a = soc.alerts_as_of(self.run, D2 + 3600)
        self.assertEqual(a.set_index("alert_id")["status"].to_dict(), {"A1": soc.INVESTIGATING})
        self.assertNotIn("verdict", a.columns)
        a = soc.alerts_as_of(self.run, D2 + 7200).set_index("alert_id")["status"].to_dict()
        self.assertEqual(a, {"A1": soc.MALICIOUS, "A2": soc.INVESTIGATING})
        a = soc.alerts_as_of(self.run, D2 + 10800).set_index("alert_id")["status"].to_dict()
        self.assertEqual(a, {"A1": soc.MALICIOUS, "A2": soc.BENIGN})

    def test_actions_start_at_the_verdict_and_lift_at_recovery(self):
        self.assertTrue(soc.actions_as_of(self.run, D2 + 7199).empty)
        state = soc.actions_as_of(self.run, D2 + 7200).set_index("action_id")["state"].to_dict()
        self.assertEqual(state, {"A1-1": soc.IN_FORCE, "A1-2": soc.IN_FORCE})
        state = soc.actions_as_of(self.run, D2 + 10800).set_index("action_id")["state"].to_dict()
        self.assertEqual(state, {"A1-1": soc.LIFTED, "A1-2": soc.IN_FORCE})
        self.assertEqual(soc.in_force(self.run, D2 + 10800, soc.RESET_ACCOUNT), set())
        self.assertEqual(soc.in_force(self.run, D2 + 10800, soc.ISOLATE_HOST), {"C_SYN_02"})
        self.assertEqual(soc.in_force(self.run, 2 * D2 + 7200, soc.ISOLATE_HOST), set())
        self.assertEqual(soc.in_force_until(self.run, D2 + 7200, soc.RESET_ACCOUNT), {"U_SYN_01": D2 + 10800})

    def _logons(self):
        """Logons around the invented run's actions: reset U_SYN_01 [D2+7200, D2+10800), isolate C_SYN_02
        [D2+7200, 2*D2+7200), and one eradicated red team logon."""
        return pd.DataFrame(
            [(D2 + 9000, "U_SYN_05", "C_SYN_02", "C_SYN_04"),       # from the isolated host: blocked
             (D2 + 9000, "U_SYN_08", "C_SYN_07", "C_SYN_02"),       # to the isolated host: blocked
             (D2 + 9000, "U_SYN_01", "C_SYN_07", "C_SYN_06"),       # by the reset account: blocked
             (D2 + 10800, "U_SYN_01", "C_SYN_07", "C_SYN_06"),      # account back: kept
             (D2 + 7199, "U_SYN_05", "C_SYN_02", "C_SYN_04"),       # before the actions: kept
             (2 * D2 + 7200, "U_SYN_05", "C_SYN_02", "C_SYN_04"),   # host back: kept
             (3 * D2 + 100, "U_SYN_01", "C_SYN_02", "C_SYN_06"),    # eradicated: blocked
             (3 * D2 + 100, "U_SYN_01", "C_SYN_07", "C_SYN_06")],   # another source: kept
            columns=soc.EVENT_KEY, index=range(10, 18))

    def test_drop_blocked_follows_actions_and_eradication(self):
        logons = self._logons()
        kept = [13, 14, 15, 17]
        self.assertEqual(list(soc.drop_blocked(logons, self.run).index), kept)
        renamed = logons.rename(columns={"src_user": "user_id"})
        self.assertEqual(list(soc.drop_blocked(renamed, self.run, user="user_id").index), kept)

    def test_blocked_sql_matches_drop_blocked(self):
        import duckdb
        con = duckdb.connect()
        soc.register(con, self.run)
        con.register("logons", self._logons().reset_index(names="row"))
        rows = con.execute(f"SELECT row FROM logons l WHERE NOT ({soc.blocked_sql('l')}) ORDER BY row").fetchall()
        self.assertEqual([r for (r,) in rows], [13, 14, 15, 17])

    def test_confirmed_logons_appear_at_the_verdict(self):
        self.assertTrue(soc.confirmed_as_of(self.run, D2 + 7199).empty)
        self.assertEqual(len(soc.confirmed_as_of(self.run, D2 + 7200)), 2)

if __name__ == "__main__":
    unittest.main()
