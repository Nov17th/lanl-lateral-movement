"""Check the alert review: Yes/No/No data answers, the label rule, Kappa, and the review SQL on tiny made-up tables."""

import sys
import unittest
from pathlib import Path

import duckdb
import pandas as pd

PIPELINE = Path(__file__).resolve().parent.parent / "pipeline"
sys.path.insert(0, str(PIPELINE))
import run_review as rr  # noqa: E402

NAN = float("nan")


def insert(con, sql, rows):
    """executemany of DuckDB refuses an empty list."""
    rows = list(rows)
    if rows:
        con.executemany(sql, rows)


def item(**kw):
    """Evidence of one item: quiet defaults (every question No), changed by kw."""
    base = dict(day=10, e_remote_logons=5, e1_bad_rows=0, e2_service_batch_share=0.0, e3_quiet_days=0, e3_median_dst=NAN,
                e4_median_users_day=0.0, e5_new_edges=0, e6_ntlm_hour=0.0, e6_ntlm_hist=0.0, e7_src_first_day=1,
                e7_src_out_days_prev7=5, e8_dst_has_proc_before=True, e8_new_procs_10min=0, e_user_days_prev7=3)
    base.update(kw)
    return base


class AnswerTests(unittest.TestCase):
    def test_all_no_by_default(self):
        a = rr.answers(item())
        self.assertEqual([a[f"q{i}"] for i in range(1, 9)], ["No"] * 8)

    def test_thresholds_are_inclusive(self):
        self.assertEqual(rr.answers(item(e2_service_batch_share=0.5))["q2"], "Yes")
        self.assertEqual(rr.answers(item(e2_service_batch_share=0.49))["q2"], "No")
        self.assertEqual(rr.answers(item(e3_quiet_days=20, e3_median_dst=5))["q3"], "Yes")
        self.assertEqual(rr.answers(item(e3_quiet_days=19, e3_median_dst=5))["q3"], "No")
        self.assertEqual(rr.answers(item(e3_quiet_days=20, e3_median_dst=4.5))["q3"], "No")
        self.assertEqual(rr.answers(item(e4_median_users_day=10))["q4"], "Yes")
        self.assertEqual(rr.answers(item(e5_new_edges=3))["q5"], "Yes")
        self.assertEqual(rr.answers(item(e5_new_edges=2))["q5"], "No")
        self.assertEqual(rr.answers(item(e7_src_out_days_prev7=1))["q7"], "Yes")
        self.assertEqual(rr.answers(item(e7_src_out_days_prev7=2))["q7"], "No")

    def test_ntlm_needs_a_jump_not_only_ntlm(self):
        self.assertEqual(rr.answers(item(e6_ntlm_hour=0.9, e6_ntlm_hist=0.04))["q6"], "Yes")
        self.assertEqual(rr.answers(item(e6_ntlm_hour=0.9, e6_ntlm_hist=0.8))["q6"], "No")   # always NTLM: not unusual
        self.assertEqual(rr.answers(item(e6_ntlm_hour=0.1, e6_ntlm_hist=0.0))["q6"], "No")

    def test_no_data(self):
        self.assertEqual(rr.answers(item(e6_ntlm_hist=NAN))["q6"], "No data")                    # no history
        self.assertEqual(rr.answers(item(e7_src_first_day=10))["q7"], "No data")                  # host first seen that day
        self.assertEqual(rr.answers(item(e7_src_first_day=NAN))["q7"], "No data")
        self.assertEqual(rr.answers(item(e8_dst_has_proc_before=False))["q8"], "No data")         # every process is new
        self.assertEqual(rr.answers(item(e5_new_edges=NAN))["q5"], "No data")                     # no logon time
        self.assertEqual(rr.answers(item(e_remote_logons=0))["q2"], "No data")

    def test_user_without_logons_in_days_31_to_58_is_no_not_no_data(self):
        self.assertEqual(rr.answers(item(e3_quiet_days=NAN))["q3"], "No")


class LabelTests(unittest.TestCase):
    def lab(self, **kw):
        r = item(**kw)
        return rr.label(rr.answers(r), r)

    def test_b_comes_first(self):
        self.assertEqual(self.lab(e1_bad_rows=2, e5_new_edges=9, e8_new_procs_10min=3)[0], "b")

    def test_c_needs_two_yes_in_q5_to_q8(self):
        self.assertEqual(self.lab(e5_new_edges=9)[0], "a")
        self.assertEqual(self.lab(e5_new_edges=9, e8_new_procs_10min=1)[0], "c")
        self.assertEqual(self.lab(e5_new_edges=9, e6_ntlm_hour=0.8, e6_ntlm_hist=0.0)[0], "c")

    def test_c_even_when_a_benign_reason_exists(self):
        lab, _ = self.lab(e5_new_edges=9, e8_new_procs_10min=1, e4_median_users_day=50)
        self.assertEqual(lab, "c")

    def test_no_data_does_not_count_as_yes(self):
        self.assertEqual(self.lab(e5_new_edges=9, e6_ntlm_hist=NAN, e7_src_first_day=10, e8_dst_has_proc_before=False)[0], "a")

    def test_a_reasons(self):
        self.assertEqual(self.lab()[1], ["no_reason_found"])
        self.assertEqual(self.lab(e_user_days_prev7=0)[1], ["cold_start_account"])
        self.assertEqual(self.lab(e2_service_batch_share=1.0, e4_median_users_day=30)[1], ["service_or_batch", "shared_server_destination"])
        self.assertEqual(self.lab(e3_quiet_days=25, e3_median_dst=8)[1], ["regular_multi_host_account"])


class KappaTests(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(rr.cohen_kappa(list("aacc"), list("aacc")), 1.0)
        self.assertAlmostEqual(rr.cohen_kappa(list("aacc"), list("accc")), 0.5)      # p_o 0.75, p_e 0.5
        self.assertAlmostEqual(rr.cohen_kappa(list("aaaa"), list("aaaa")), 1.0)      # one label only: p_e = 1
        self.assertLess(rr.cohen_kappa(list("aacc"), list("ccaa")), 0)


class ReviewSqlTests(unittest.TestCase):
    """pipeline/review/*.sql on made-up tables. Main red team host M; item day 3 hour 5; time = 2*86400 + 5*3600 + 100."""

    T = 2 * 86400 + 5 * 3600 + 100
    HOUR = [T, T + 600]

    def build(self, edges, redteam, au, host_day=(), edge_day=(), proc=(), dim_host=(("M", 1),)):
        con = duckdb.connect()
        con.execute("CREATE TABLE edge (src_user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, is_local BOOLEAN, first_time BIGINT, "
                    "first_day BIGINT, last_day BIGINT, n_days BIGINT, n_logon BIGINT, n_ntlm BIGINT)")
        insert(con, "INSERT INTO edge VALUES (?, ?, ?, ?, ?, ?, 3, 1, 2, 2)", [(u, s, d, loc, t, (t - 1) // 86400 + 1) for u, s, d, loc, t in edges])
        con.execute("CREATE TABLE redteam (time BIGINT, user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, day BIGINT)")
        insert(con, "INSERT INTO redteam VALUES (?, ?, ?, ?, ?)", redteam)
        con.execute("CREATE TABLE clean_auth (time BIGINT, day BIGINT, src_user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, "
                    "auth_type VARCHAR, logon_type VARCHAR, auth_orient VARCHAR)")
        insert(con, "INSERT INTO clean_auth VALUES (?, ?, ?, ?, ?, ?, ?, 'LogOn')", au)
        con.execute("CREATE TABLE host_day (day BIGINT, host VARCHAR, n_logon_out BIGINT, n_users_in BIGINT)")
        insert(con, "INSERT INTO host_day VALUES (?, ?, ?, ?)", host_day)
        con.execute("CREATE TABLE edge_day (day BIGINT, src_user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, is_local BOOLEAN)")
        insert(con, "INSERT INTO edge_day VALUES (?, ?, ?, ?, false)", edge_day)
        con.execute("CREATE TABLE dim_host (host VARCHAR, first_day BIGINT)")
        insert(con, "INSERT INTO dim_host VALUES (?, ?)", dim_host)
        con.execute("CREATE TABLE proc (time BIGINT, user VARCHAR, comp VARCHAR, proc VARCHAR, start_end VARCHAR, day BIGINT)")
        insert(con, "INSERT INTO proc VALUES (?, 'x', ?, ?, ?, ?)", proc)
        con.execute("CREATE TABLE shared (alert_id VARCHAR, user_id VARCHAR, day BIGINT, peak_hour BIGINT, primary_src_comp VARCHAR, top_dst_comp VARCHAR)")
        for prefix in ("01", "02", "03", "04", "05"):
            con.execute(next((PIPELINE / "review").glob(f"{prefix}_*.sql")).read_text(encoding="utf-8"))
        return con

    def test_items_are_the_unlabelled_remote_edges_of_the_main_host(self):
        T = self.T
        edges = [("U1", "M", "D1", False, T, ), ("U1", "M", "D2", False, T), ("U1", "M", "M", True, T),      # D1 labelled, M->M local
                 ("U1", "X", "D3", False, T), ("U2", "M", "D4", False, T + 3600)]                            # other source host; later hour
        redteam = [(T, "U1", "M", "D1", 3)] * 3 + [(T, "U9", "X", "D3", 3)]                                  # M has the most steps
        con = self.build(edges, redteam, au=[])
        ids = sorted(r[0] for r in con.execute("SELECT alert_id FROM item0 WHERE kind = 'c17693'").fetchall())
        self.assertEqual(ids, ["U1>D2|d3|h5", "U2>D4|d3|h6"])
        self.assertEqual(con.execute("SELECT value FROM c17693_scope WHERE metric = 'edges_unlabelled'").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT value FROM c17693_scope WHERE metric = 'edges_labelled'").fetchone()[0], 1)

    def evidence(self, con, alert_id="U1>D2|d3|h5"):
        return con.execute("SELECT * FROM ev JOIN e8 USING (alert_id) WHERE alert_id = ?", [alert_id]).df().iloc[0]

    def test_q5_counts_new_edges_of_the_source_host_in_the_same_hour_for_users_seen_before(self):
        T = self.T
        old = 86401    # an older edge, first seen on day 2
        edges = [("U1", "M", "D2", False, T),                  # the item
                 ("K1", "M", "E1", False, T + 60),             # new edge, known user (has an older edge): counts
                 ("K2", "M", "E2", False, T + 120),            # counts
                 ("N1", "M", "E3", False, T + 180),            # brand-new account: first_day = day 3, not counted
                 ("K1", "X", "E4", False, T + 60),             # other source host: not counted
                 ("K2", "M", "E5", False, T + 7200),           # other hour: not counted
                 ("K1", "M", "E6", False, old), ("K2", "M", "E7", False, old)]
        con = self.build(edges, [(T, "U9", "M", "Z", 3)], au=[(T, 3, "U1", "M", "D2", "NTLM", "Network")])
        e = self.evidence(con)
        # in the item's hour on M: the item itself (U1 is new on day 3: not counted), E1 and E2 (K1, K2 have older edges)
        self.assertEqual(int(e["e5_new_edges"]), 2)

    def test_q6_ntlm_share_of_the_hour_and_of_the_history(self):
        T = self.T
        au = [(T, 3, "U1", "M", "D2", "NTLM", "Network"), (T + 10, 3, "U1", "M", "D3", "Kerberos", "Network"),
              (86400 + 5, 2, "U1", "M", "D3", "Kerberos", "Network"), (86400 + 9, 2, "U1", "M", "D4", "Kerberos", "Network"),
              (86400 + 12, 2, "U1", "M", "D5", "Kerberos", "Network"), (86400 + 15, 2, "U1", "M", "D6", "NTLM", "Network")]
        con = self.build([("U1", "M", "D2", False, T)], [(T, "U9", "M", "Z", 3)], au=au)
        e = self.evidence(con)
        self.assertAlmostEqual(e["e6_ntlm_hour"], 0.5)
        self.assertAlmostEqual(e["e6_ntlm_hist"], 0.25)       # days before day 3 only

    def test_q7_counts_days_with_remote_logons_of_the_source_host(self):
        T = self.T
        host_day = [(d, "M", n, 0) for d, n in [(1, 4), (2, 0), (3, 9)]] + [(3, "Q", 5, 0)]
        con = self.build([("U1", "M", "D2", False, T)], [(T, "U9", "M", "Z", 3)], au=[], host_day=host_day, dim_host=[("M", 1)])
        e = self.evidence(con)
        self.assertEqual(int(e["e7_src_out_days_prev7"]), 1)    # day 1 only: day 2 has no logon, day 3 is the item's own day
        self.assertEqual(int(e["e7_src_first_day"]), 1)

    def test_q8_first_seen_process_within_ten_minutes_after_a_logon(self):
        T = self.T
        au = [(T, 3, "U1", "M", "D2", "NTLM", "Network"), (T + 1000, 3, "U1", "M", "D2", "NTLM", "Network")]
        proc = [(100, "D2", "P1", "Start", 1),            # P1 seen on day 1: never new
                (T + 100, "D2", "P1", "Start", 3),
                (T + 300, "D2", "P2", "Start", 3),        # first time ever, 5 min after the first logon: counts
                (T + 700, "D2", "P3", "Start", 3),        # 700 s after the first logon: outside it
                (T + 1500, "D2", "P4", "Start", 3),       # 500 s after the second logon (same hour): counts
                (T + 200, "D2", "P5", "End", 3),          # End rows are not starts
                (T + 200, "D9", "P6", "Start", 3)]        # another host
        con = self.build([("U1", "M", "D2", False, T)], [(T, "U9", "M", "Z", 3)], au=au, proc=proc)
        e = self.evidence(con)
        self.assertEqual(int(e["e8_new_procs_10min"]), 2)
        self.assertTrue(bool(e["e8_dst_has_proc_before"]))

    def test_q8_has_no_data_when_the_destination_has_no_proc_before_the_day(self):
        T = self.T
        con = self.build([("U1", "M", "D2", False, T)], [(T, "U9", "M", "Z", 3)], au=[(T, 3, "U1", "M", "D2", "NTLM", "Network")],
                         proc=[(T + 100, "D2", "P2", "Start", 3)])
        self.assertFalse(bool(self.evidence(con)["e8_dst_has_proc_before"]))

    def test_shared_alert_takes_the_first_logon_of_the_hour_from_that_source_to_that_destination(self):
        T = self.T
        con = self.build([("U9", "M", "Z", False, T + 7200)], [(T, "U9", "M", "Z", 3)],
                         au=[(T + 500, 3, "U1", "M", "D2", "NTLM", "Network"), (T + 50, 3, "U1", "M", "D7", "NTLM", "Network"),
                             (T + 20, 3, "U1", "Y", "D2", "NTLM", "Network")])
        con.execute("INSERT INTO shared VALUES ('s1', 'U1', 3, 5, 'M', 'D2')")
        con.execute("DELETE FROM item0"); con.execute("INSERT INTO item0 VALUES ('shared', 's1', 'U1', 3, 5, 'M', 'D2', NULL)")
        for prefix in ("02",):
            con.execute(next((PIPELINE / "review").glob(f"{prefix}_*.sql")).read_text(encoding="utf-8"))
        # D2 from M at T+500 and D2 from Y at T+20: the source must match, so T+500
        self.assertEqual(con.execute("SELECT t FROM item WHERE alert_id = 's1'").fetchone()[0], T + 500)


if __name__ == "__main__":
    unittest.main()
