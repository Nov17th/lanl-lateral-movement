"""Host direction and familiar-source evidence stays behind the replay clock."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from dashboard.lanl_data import host_remote_context, profile


def _fixture(root: Path, *, missing_day: int | None = None) -> Path:
    groups = {
        1: [("U748@DOM1", "C151", "T1", 8, 5, "Kerberos"),
            ("U1723@DOM1", "C148", "T2", 9, 3, "Kerberos"),
            ("U620@DOM1", "C17693", "T3", 10, 1, "NTLM")],
        2: [],
        3: [("U748@DOM1", "C151", "T6", 11, 2, "Kerberos"),
            ("U748@DOM1", "C17693", "C148", 15, 6, "NTLM"),
            ("U1723@DOM1", "C17693", "T4", 16, 2, "NTLM"),
            ("U620@DOM1", "C17693", "T5", 17, 1, "NTLM")],
        4: [("U748@DOM1", "C17693", "T7", 8, 1, "NTLM"),
            ("U748@DOM1", "C17693", "T8", 10, 1, "NTLM")],
    }
    edges = []
    for day, entries in groups.items():
        if day == missing_day:
            continue
        rows = []
        for user, source, destination, hour, count, auth_type in entries:
            for offset in range(count):
                stamp = (day - 1) * 86400 + hour * 3600 + offset + 1
                rows.append((stamp, user, source, destination, auth_type, "LogOn", "Success"))
                edges.append((user, source, destination, False, stamp))
        if day == 4:
            rows += [((day - 1) * 86400 + 8 * 3600 + 2, "U748@DOM1", "C17693", "T9", "NTLM", "LogOn", "Fail"),
                     ((day - 1) * 86400 + 8 * 3600 + 3, "U748@DOM1", "C17693", "C17693", "NTLM", "LogOn", "Success")]
        folder = root / "clean" / "auth" / f"day={day}"
        folder.mkdir(parents=True)
        pd.DataFrame(rows, columns=["time", "src_user", "src_comp", "dst_comp", "auth_type",
                                    "auth_orient", "outcome"]).to_parquet(folder / "events.parquet", index=False)
    edge = pd.DataFrame(edges, columns=["src_user", "src_comp", "dst_comp", "is_local", "first_time"])
    edge = edge.groupby(["src_user", "src_comp", "dst_comp", "is_local"], as_index=False).first()
    (root / "curated").mkdir()
    edge.to_parquet(root / "curated" / "edge.parquet", index=False)
    return root


class HostContextTests(unittest.TestCase):
    def test_directions_familiar_sources_and_auth_type(self):
        with tempfile.TemporaryDirectory() as directory:
            root = _fixture(Path(directory))
            now = 3 * 86400 + 9 * 3600
            summary, accounts, missing = host_remote_context(root, "C17693", now)
            self.assertEqual(missing, [])
            self.assertEqual(summary, {"incoming": 0, "source_hosts": 0, "outgoing": 11,
                                       "destination_hosts": 5, "outbound_ntlm": 11})
            by_user = accounts.set_index("user_id")
            self.assertEqual(by_user.loc["U748@DOM1", "familiar_source"], "C151")
            self.assertEqual(by_user.loc["U1723@DOM1", "familiar_source"], "C148")
            self.assertEqual(by_user.loc["U620@DOM1", "familiar_source"], "C17693 (only observed source)")
            self.assertLess(by_user.loc["U748@DOM1", "first_outbound"], now)

            inbound, _, _ = host_remote_context(root, "C148", now)
            self.assertEqual((inbound["incoming"], inbound["source_hosts"]), (6, 1))
            self.assertEqual((inbound["outgoing"], inbound["destination_hosts"]), (3, 1))

            visible, truncated = profile(root, "host", "C17693", 1, 4, now=now)
            self.assertFalse(truncated)
            self.assertIn("auth_type", visible.columns)
            self.assertIn("NTLM", visible["auth_type"].tolist())
            self.assertTrue((visible["time_seconds"] <= now).all())

    def test_missing_prior_day_does_not_claim_familiar_machine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = _fixture(Path(directory), missing_day=2)
            _, accounts, missing = host_remote_context(root, "C17693", 3 * 86400 + 9 * 3600)
            self.assertEqual(missing, [2])
            self.assertEqual(set(accounts["familiar_source"]), {"Unknown: missing prior days"})


if __name__ == "__main__":
    unittest.main()
