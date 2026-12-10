# Static reference tables

TV2 b4 handoff for TV3: `ports_iana.csv`, `ip_protocols.csv`, `logon_types.csv`.
See [the usage guide](../docs/reference-lookups.md) for column meanings,
protocol-aware LEFT JOINs, marker handling and reproducible source downloads.

`sources.json` records the 2026-12-10 snapshot, official source URLs, SHA-256
checksums and row counts. CSV keys are unique; IANA service aliases share a
single row. All numeric port values in the supplied dataset are within scope.
Anonymized tokens retain their unknown service, and unsupported inputs are
preserved by [the Python helper](../pipeline/reference_lookups.py).

Run semantic checks from the repository root:

```bash
.venv/bin/python -m unittest discover -s checks -p test_reference_lookups.py -v
```
