"""Check the ATT&CK evidence counts on hand-made labels, logons and flows. Run from the repo root:
python -m unittest tests.test_attack_evidence"""
import unittest

import duckdb

from analysis import attack_evidence as ae


def tables():
    con = duckdb.connect()
    con.execute('CREATE TABLE redteam (time BIGINT, "user" VARCHAR, src_comp VARCHAR, dst_comp VARCHAR, day BIGINT)')
    con.execute("""CREATE TABLE auth (time BIGINT, src_user VARCHAR, src_comp VARCHAR, dst_comp VARCHAR,
                   auth_type VARCHAR, logon_type VARCHAR, auth_orient VARCHAR, outcome VARCHAR)""")
    con.execute("CREATE TABLE flows (time BIGINT, src_comp VARCHAR, dst_comp VARCHAR, dst_port VARCHAR, day BIGINT)")
    con.execute("CREATE TABLE remote_logon (time BIGINT, src_comp VARCHAR, dst_comp VARCHAR, day BIGINT)")
    con.executemany("INSERT INTO redteam VALUES (?, ?, ?, ?, ?)", [
        (100, "U1@DOM1", "S", "A", 1),  # domain account; a flow to port 445 30 s later
        (100, "U1@DOM1", "S", "A", 1),  # the same step twice, as the label file has some
        (200, "U2@B", "S", "B", 1),     # local account of the destination; only flows back from B, near it
        (300, "U3@C9", "S", "D", 1),    # local account of another host; a flow to port 445 at +61 s; not in auth
    ])
    con.executemany("INSERT INTO auth VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
        (100, "U1@DOM1", "S", "A", "NTLM", "Network", "LogOn", "Success"),
        (100, "U1@DOM1", "S", "A", "NTLM", "Network", "LogOn", "Success"),  # the same logon twice in one second
        (200, "U2@B", "S", "B", "NTLM", "Network", "LogOn", "Success"),
        (200, "U2@B", "S", "B", "NTLM", "Network", "LogOn", "Fail"),  # a second row that differs in outcome
        (200, "U2@B", "S", "C", "Kerberos", "Network", "LogOn", "Success"),  # another destination: not the step's
    ])
    con.executemany("INSERT INTO flows VALUES (?, ?, ?, ?, ?)", [
        (130, "S", "A", "445", 1), (210, "B", "S", "N5", 1), (205, "B", "S", "445", 1), (361, "S", "D", "445", 1),
        (500, "X", "Y", "135", 1), (500, "X", "Z", "N9", 1),
    ])
    con.executemany("INSERT INTO remote_logon VALUES (?, ?, ?, ?)", [
        (100, "S", "A", 1),  # also a red team pair-day: counts as red team only
        (400, "X", "Y", 1), (400, "X", "Z", 1), (400, "X", "W", 1), (400, "X", "Y", 2),
    ])
    return con


class AttackEvidenceTests(unittest.TestCase):
    def test_account_kinds(self):
        kinds = ae.account_kinds(tables()).set_index("kind")
        self.assertEqual(kinds["steps"].tolist(), [2, 1, 1])
        self.assertEqual(kinds["accounts"].tolist(), [1, 1, 1])

    def test_auth_fields(self):
        fields = ae.auth_fields(tables()).set_index("outcome")
        self.assertEqual(fields.loc["Success", "steps"], 3)  # both rows of the step at 100 and the one at 200
        self.assertEqual(fields.loc["Fail", "steps"], 1)
        self.assertEqual(set(fields["auth_type"]), {"NTLM"})

    def test_flow_pairs(self):
        pairs = ae.flow_pairs(tables(), [1]).set_index("group")
        self.assertEqual(pairs.loc["red team", ["total", "with_flow", "with_smb", "with_rpc"]].tolist(), [3, 2, 2, 0])
        self.assertEqual(pairs.loc["other remote logons", ["total", "with_flow", "with_smb", "with_rpc"]].tolist(),
                         [3, 2, 0, 1])

    def test_flows_near_steps(self):
        near = ae.flows_near_steps(tables(), [1]).iloc[0]
        self.assertEqual([near["total"], near["with_flow"], near["with_smb"], near["with_rpc"]], [3, 2, 1, 0])


if __name__ == "__main__":
    unittest.main()
