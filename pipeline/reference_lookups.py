"""Reference-only enrichment; preserve unknowns and never decode LANL N<k> IDs."""
import csv
from pathlib import Path
import re

DEFAULT_REFERENCES = Path(__file__).resolve().parents[1] / "references"
NON_LOGON_EVENTS = {"LogOff", "TGS", "TGT", "AuthMap", "ScreenLock", "ScreenUnlock"}


def unique_rows(path, key):
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    indexed = {}
    for row in rows:
        identity = key(row)
        if identity in indexed:
            raise ValueError(f"Duplicate lookup key in {path.name}: {identity}")
        indexed[identity] = row
    return indexed


class ReferenceLookup:
    def __init__(self, directory=DEFAULT_REFERENCES):
        directory = Path(directory)
        self.ports = unique_rows(directory / "ports_iana.csv", lambda r: (int(r["port"]), r["transport"]))
        self.protocols = unique_rows(directory / "ip_protocols.csv", lambda r: int(r["protocol_number"]))
        self.logon_types = unique_rows(directory / "logon_types.csv", lambda r: r["lanl_value"])

    def port(self, token, protocol):
        value = str(token) if token is not None else ""
        proto_text = str(protocol)
        proto = self.protocols.get(int(proto_text)) if re.fullmatch(r"[0-9]+", proto_text) else None
        transport = (proto["port_transport"] or None) if proto else None
        result = {"port_token": token, "port_number": None, "transport": transport,
                  "service_names": None, "lookup_status": "invalid_port"}
        if re.fullmatch(r"N[0-9]+", value):
            result["lookup_status"] = "anonymized"
        elif token is None or value in {"", "?"}:
            result["lookup_status"] = "missing"
        elif re.fullmatch(r"[0-9]+", value) and 0 <= int(value) <= 65535:
            result["port_number"] = number = int(value)
            if proto is None:
                result["lookup_status"] = "unsupported_protocol"
            elif transport is None:
                result["lookup_status"] = "not_applicable_protocol"
            elif number >= 49152:
                result["lookup_status"] = "dynamic_private"
            else:
                row = self.ports.get((number, transport))
                result["lookup_status"] = row["registration_status"] if row else "not_in_snapshot"
                result["service_names"] = (row["service_names"] or None) if row else None
        return result

    def logon(self, value, auth_orient=None):
        row = self.logon_types.get(value)
        result = {"lanl_value": value, "windows_logon_id": None, "meaning": None, "lookup_status": "unmapped"}
        if row is None:
            return result
        result["meaning"] = row["meaning"]
        if value == "?":
            result["lookup_status"] = ("missing" if auth_orient == "LogOn" else
                                       "not_applicable" if auth_orient in NON_LOGON_EVENTS else "context_required")
        elif value == "N/A":
            result["lookup_status"] = "invalid_marker" if auth_orient == "LogOn" else "not_applicable"
        else:
            result.update(windows_logon_id=int(row["windows_logon_id"]), lookup_status="documented")
        return result
