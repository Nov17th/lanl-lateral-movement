#!/usr/bin/env python3
"""Build compact, unique-key IANA lookups from downloaded official CSVs.

The optional port profile selects numeric port values only. No LANL records or
counts are copied into the reference files. Without a profile, reuse the checked
in port scope; IANA source CSVs and their hashes allow reproducing the snapshot.
"""
import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
CORE_PORTS = {0, 53, 88, 123, 135, 137, 138, 139, 389, 445, 464, 636, 3268, 3269, 3389, 5985, 5986}
SERVICE_URL = "https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.csv"
PROTOCOL_URL = "https://www.iana.org/assignments/protocol-numbers/protocol-numbers-1.csv"
MS_LOGON_URL = "https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/event-4624"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def bounds(value):
    match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", value)
    return (int(match[1]), int(match[2] or match[1])) if match else None


def port_rows(source_rows, scope):
    intervals = []
    for row in source_rows:
        interval = bounds(row["Port Number"])
        transport = row["Transport Protocol"].lower()
        # A named service without a transport is not evidence for TCP or UDP.
        # Unnamed all-transport reservation/unassigned ranges can still apply.
        if interval and (transport in {"tcp", "udp"} or (not transport and not row["Service Name"])):
            intervals.append((interval, transport, row))
    for port in sorted(scope):
        for transport in ("tcp", "udp"):
            matches = [r for (low, high), proto, r in intervals
                       if low <= port <= high and proto in {transport, ""}]
            names = sorted({r["Service Name"] for r in matches if r["Service Name"]})
            if port >= 49152:
                status, names = "dynamic_private", []
            elif names:
                status = "assigned"
            elif any("reserved" in r["Description"].lower() for r in matches):
                status = "reserved"
            elif any(r["Description"].lower().startswith("unassigned") for r in matches):
                status = "unassigned"
            else:
                status = "not_listed"
            yield {"port": port, "transport": transport, "service_names": "|".join(names),
                   "registration_status": status}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iana-services", required=True, type=Path)
    parser.add_argument("--iana-protocols", required=True, type=Path)
    parser.add_argument("--snapshot-date", required=True, type=date.fromisoformat)
    parser.add_argument("--port-profile", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "references")
    args = parser.parse_args()
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    scope = set(CORE_PORTS)
    if args.port_profile:
        for row in read_csv(args.port_profile):
            token = row["token"]
            if re.fullmatch(r"[0-9]+", token):
                number = int(token)
                if not 0 <= number <= 65535:
                    raise ValueError("Numeric port outside the valid range")
                scope.add(number)
    elif (out / "ports_iana.csv").exists():
        scope.update(int(row["port"]) for row in read_csv(out / "ports_iana.csv"))

    ports = list(port_rows(read_csv(args.iana_services), scope))
    assert len(ports) == len(scope) * 2
    assert len({(r["port"], r["transport"]) for r in ports}) == len(ports)
    write_csv(out / "ports_iana.csv", ["port", "transport", "service_names", "registration_status"], ports)

    source_protocols = {int(r["Decimal"]): r for r in read_csv(args.iana_protocols)
                        if r["Decimal"].isdigit()}
    protocols = [{"protocol_number": n, "keyword": source_protocols[n]["Keyword"],
                  "port_transport": {6: "tcp", 17: "udp"}.get(n, "")}
                 for n in (1, 6, 17, 41)]
    write_csv(out / "ip_protocols.csv", ["protocol_number", "keyword", "port_transport"], protocols)

    files = {}
    for name in ("ports_iana.csv", "ip_protocols.csv", "logon_types.csv"):
        if not (out / name).exists():
            raise ValueError("Prepare the Microsoft/project logon reference first: " + name)
        files[name] = {"rows": len(read_csv(out / name)), "sha256": digest(out / name)}
    manifest = {"snapshot_date": args.snapshot_date.isoformat(),
                "iana_services": {"url": SERVICE_URL, "sha256": digest(args.iana_services)},
                "iana_protocols": {"url": PROTOCOL_URL, "sha256": digest(args.iana_protocols)},
                "microsoft_logon_types": {"url": MS_LOGON_URL, "method": "documented IDs/names with concise paraphrases"},
                "project_markers": {"path": "pipeline/clean/auth_02_na_by_event.sql", "values": ["?", "N/A"]},
                "scope": {"numeric_ports": len(scope), "transports": ["tcp", "udp"],
                          "note": "Numeric port vocabulary plus Windows background ports; no anonymized ID decoding"},
                "files": files}
    (out / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Built {len(ports)} unique port/transport rows and {len(protocols)} protocol rows")


if __name__ == "__main__":
    main()
