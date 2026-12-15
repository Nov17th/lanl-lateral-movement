"""Verify semantic edge cases against the checked-in official-source snapshot."""
import csv
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.reference_lookups import ReferenceLookup  # noqa: E402
from pipeline.build_reference_lookups import port_rows  # noqa: E402


class LookupChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = ReferenceLookup()

    def test_transport_changes_the_meaning(self):
        self.assertEqual(self.ref.port("512", 6)["service_names"], "exec")
        self.assertEqual(self.ref.port("512", 17)["service_names"], "biff|comsat")

    def test_anonymized_port_suffix_is_never_decoded(self):
        for token in ("N445", "N135", "N0"):
            with self.subTest(token=token):
                result = self.ref.port(token, 6)
                self.assertEqual(result["lookup_status"], "anonymized")
                self.assertIsNone(result["port_number"])
                self.assertIsNone(result["service_names"])

    def test_non_transport_protocols_have_no_port_service(self):
        for protocol in (1, 41):
            result = self.ref.port("445", protocol)
            self.assertEqual(result["lookup_status"], "not_applicable_protocol")
            self.assertIsNone(result["service_names"])

    def test_unknown_and_invalid_inputs_are_retained(self):
        for token in ("-1", "65536", "445/tcp", " 445 "):
            self.assertEqual(self.ref.port(token, 6)["lookup_status"], "invalid_port")
        self.assertEqual(self.ref.port("?", 6)["lookup_status"], "missing")
        self.assertEqual(self.ref.port(None, 6)["lookup_status"], "missing")
        self.assertEqual(self.ref.port("445", 132)["lookup_status"], "unsupported_protocol")
        self.assertEqual(self.ref.port("49151", 6)["lookup_status"], "not_in_snapshot")

    def test_registration_status_and_ranges(self):
        self.assertEqual(self.ref.port("0", 6)["lookup_status"], "reserved")
        self.assertEqual(self.ref.port("15", 6)["lookup_status"], "unassigned")
        self.assertEqual(self.ref.port("6007", 6)["service_names"], "x11")
        for port in ("49152", "57000", "65535"):
            result = self.ref.port(port, 17)
            self.assertEqual(result["lookup_status"], "dynamic_private")
            self.assertIsNone(result["service_names"])

    def test_unspecified_registry_transport_is_not_guessed(self):
        source = [{"Port Number": "4000-4999", "Transport Protocol": "",
                   "Service Name": "unspecified", "Description": "Example"}]
        for row in port_rows(source, {4224}):
            self.assertEqual(row["registration_status"], "not_listed")
            self.assertEqual(row["service_names"], "")

    def test_logon_markers_require_context(self):
        self.assertEqual(self.ref.logon("?", "LogOn")["lookup_status"], "missing")
        self.assertEqual(self.ref.logon("?", "TGS")["lookup_status"], "not_applicable")
        self.assertEqual(self.ref.logon("?")["lookup_status"], "context_required")
        self.assertEqual(self.ref.logon("N/A", "LogOn")["lookup_status"], "invalid_marker")
        self.assertIsNone(self.ref.logon("N/A", "TGS")["windows_logon_id"])
        self.assertEqual(self.ref.logon("Network", "LogOff")["windows_logon_id"], 3)

    def test_logon_names_are_not_guessed_from_numbers(self):
        self.assertEqual(self.ref.logon("Network", "LogOn")["windows_logon_id"], 3)
        self.assertEqual(self.ref.logon("3", "LogOn")["lookup_status"], "unmapped")
        self.assertEqual(self.ref.logon("FutureType", "LogOn")["lookup_status"], "unmapped")

    def test_duplicate_join_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            for source in (ROOT / "references").glob("*.csv"):
                shutil.copyfile(source, dest / source.name)
            with (dest / "ports_iana.csv").open(newline="") as stream:
                row = next(csv.DictReader(stream))
            with (dest / "ports_iana.csv").open("a", newline="") as stream:
                csv.writer(stream).writerow(row.values())
            with self.assertRaisesRegex(ValueError, "Duplicate lookup key"):
                ReferenceLookup(dest)


if __name__ == "__main__":
    unittest.main()
