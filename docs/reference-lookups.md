# TV2 b4: port and logon-type references

These small CSVs are reference facts for TV3's integration work. They contain
no LANL event rows, port frequencies, anonymized port IDs or attack labels.
The source snapshot is 2026-12-10; [sources.json](../references/sources.json)
records the official URLs, source SHA-256 values, row counts and output hashes.

## Port lookup

[ports_iana.csv](../references/ports_iana.csv) has one row per `(port, transport)`:
`port` is an integer, `transport` is `tcp` or `udp`, `service_names` is a
pipe-separated set of IANA names, and `registration_status` is assigned,
unassigned, reserved, dynamic_private or not_listed. Empty names mean no assigned
service name in the snapshot. The 331-port scope covers all 325 numeric values
in the supplied flows plus 0, 3268, 3269, 3389, 5985 and 5986 as background
references. It is not the whole 0–65535 registry.

Use [ip_protocols.csv](../references/ip_protocols.csv) to map protocol 6 → tcp
and 17 → udp. Protocol 1 is ICMP and 41 is IPv6 encapsulation; a port-service
join is not applicable to those records. Unknown protocols remain unsupported.
The mappings come from [IANA protocol numbers](https://www.iana.org/assignments/protocol-numbers/).

[LANL describes](https://csr.lanl.gov/data/cyber1/) the anonymization of port
values. Preserve a token such as `N445`; its suffix does not identify port 445.
Do not strip `N`, fill unknown ports with zero, or infer a hidden dynamic RPC
port. Numeric high ports 49152–65535 remain dynamic/private without an assigned
service. A current registration can differ from the dataset's historical use.

The [IANA service registry](https://www.iana.org/assignments/service-names-port-numbers/)
associates names with port/transport combinations, but a registration does not
prove which application generated traffic. Multiple names are retained in a
single cell: UDP/512 is `biff|comsat`, whereas TCP/512 is `exec`. This preserves
candidate names without multiplying joined event rows. Port ranges are handled
too: the IANA X11 range includes ports 6000–6007 in this snapshot.

### Windows interpretation

| Port | Typical Windows interpretation | Current project use |
|---|---|---|
| 135/TCP | RPC endpoint mapper | One of the fan-out ports |
| 139/TCP | NetBIOS session / SMB | One of the fan-out ports |
| 445/TCP | Direct SMB | One of the fan-out ports |
| 3389/TCP or UDP | Remote Desktop | Background reference; not an observed numeric token in this snapshot |

Source: [Microsoft's service and port overview](https://learn.microsoft.com/en-us/troubleshoot/windows-server/networking/service-overview-and-network-port-requirements).
RPC can also use dynamically selected ports; these three ports do not enumerate
all RPC traffic. The existing `host_day.fanout_smb_rpc` definition is a port-only
heuristic: distinct destination hosts where `dst_port IN ('135','139','445')`,
as written in [step 02](../pipeline/curated/02_host_day.sql). It currently has no
protocol predicate. The reference handoff does not rebuild or redefine that
metric; any revised feature needs an explicit version and comparable reports.

### Join without losing or duplicating events

Run from the repository root, substituting the actual external Parquet path:

```sql
WITH ports AS (
    SELECT * FROM read_csv('references/ports_iana.csv', header=true,
        columns={'port':'INTEGER', 'transport':'VARCHAR',
                 'service_names':'VARCHAR', 'registration_status':'VARCHAR'})
), flows AS (
    SELECT * FROM read_parquet('<LANL_OUT>/flows/day=*/*.parquet',
                              hive_partitioning=true)
)
SELECT f.*, p.service_names AS dst_service_candidates,
       p.registration_status AS dst_registry_status
FROM flows f
LEFT JOIN ports p
  ON p.transport = CASE f.protocol WHEN 6 THEN 'tcp' WHEN 17 THEN 'udp' END
 AND p.port = CASE WHEN regexp_full_match(f.dst_port, '[0-9]+')
                  THEN try_cast(f.dst_port AS INTEGER) END;
```

Use the same pattern for `src_port`. Keep the LEFT JOIN and the original token;
NULL reference fields mean no match, not zero traffic. The unique reference
key guarantees at most one match per event. The Python helper additionally
distinguishes anonymized, missing, invalid, unsupported and out-of-snapshot
cases without dropping an input:

```python
from pipeline.reference_lookups import ReferenceLookup

ref = ReferenceLookup()
ref.port('445', 6)                 # microsoft-ds, candidate registration
ref.port('N445', 6)                # anonymized, no service name
ref.port('445', 1)                 # not_applicable_protocol
ref.logon('Network', 'LogOn')      # explanatory Windows logon ID 3
ref.logon('?', 'TGS')              # not_applicable, no numeric ID
```

## Logon type

[logon_types.csv](../references/logon_types.csv) maps exact LANL text labels to
the numeric IDs documented in [Microsoft event 4624](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/event-4624).
The ID explains a logon category; it is not an event ID or proof of an attack.
All nine named types observed in raw are covered; System and the two cached
variants are included for reference. Join on `lanl_value`, not on guessed IDs.

`NetworkCleartext` means an unhashed password reached the authentication
package; the name alone does not establish plaintext network transmission.
`NewCredentials` describes alternate outbound credentials with the same local
identity. Neither category by itself identifies malicious activity.

`?` and `N/A` have no Windows numeric ID. For the supplied data, interpret `?`
on `LogOn` as missing and on the known non-LogOn event kinds as not applicable.
Without the event kind, the helper returns context_required. The clean pipeline
replaces only `?` outside LogOn with `N/A`; known LogOff type labels remain
intact. `N/A` on LogOn is an invalid project marker. See
[the exact cleaning rule](../pipeline/clean/auth_02_na_by_event.sql).

## Reproduce the reference snapshot

Keep the official IANA source CSV downloads outside Git. With the same inputs
whose hashes appear in sources.json, the following recreates the IANA outputs
and manifest using the checked-in port scope:

```bash
.venv/bin/python pipeline/build_reference_lookups.py \
  --iana-services <external-sources>/iana_services.csv \
  --iana-protocols <external-sources>/iana_protocols.csv \
  --snapshot-date 2026-12-10
```

The initial build used an external numeric-port profile. `--port-profile`
accepts a CSV with a `token` column to extend the scope for a new dataset;
anonymized tokens are ignored. Microsoft rows are concise, manually reviewed
paraphrases with exact IDs/names. Review a changed upstream source and refresh
the snapshot date and manifest together. No live Internet lookup is required
when consuming the checked-in reference CSVs.
