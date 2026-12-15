# TV2 b1: raw and clean HDFS handoff

Checked: 2026-12-10 21:55 (+07).

Subsequent check: [TV2 b2](tv2-b2.md) completed at 22:23 on the same day.
The b1 results and remaining-scope notes below describe the 21:55 snapshot.

Status: TV2 b1 complete on the local storage cluster.

The plan's TV2 b1 requires a running Docker cluster with one NameNode, three
DataNodes, replication 2, raw and clean data, and a NameNode UI screenshot.
The one-DataNode failure test belongs to TV2 b2 and has not been performed.

## Imported snapshot

| Layer | Files | Bytes | Rows |
|---|---:|---:|---:|
| Raw, five sources | 219 | 11,818,299,458 | 1,648,275,307 |
| Clean auth, days 1–58 | 58 | 3,979,143,273 | 331,860,902 |
| **Physical HDFS files, excluding replicas** | **277** | **15,797,442,731** | **1,980,136,209** |

Raw inventory and full read-back checksums were recorded on 2026-12-07.
Raw counts, read-only permissions and HEALTHY status were checked again during
the clean import. The previous raw report is [phase2.md](phase2.md).

Clean source: [TV3 Drive folder](https://drive.google.com/drive/folders/1QiAQFovrH2l3LDBj3sR4fFJTpNN0sm7I).
The import pins Drive file IDs, sizes and source SHA-256 values in an external
manifest, matched against the per-day CSV at repository commit
`0abb0875c707d94e6563326122dd66668c282ad6`.

## Acceptance checks

| Check | Result |
|---|---|
| Services | One NameNode and three DataNodes, all running and healthy |
| Live DataNodes | 3 |
| Configured / observed replication | 2 / 2.0 |
| Clean source SHA-256 / HDFS full read-back | 58/58 match |
| Clean files / validated blocks | 58 / 58 |
| Clean fsck | HEALTHY; 0 missing, corrupt, under-replicated or mis-replicated blocks |
| Raw count and byte total | Unchanged, 219 files / 11,818,299,458 bytes |
| Raw fsck | HEALTHY; previous 219/219 read-back checksums retained |
| Raw and clean permissions | Directories 555, files 444; host raw also read-only |
| Clean rows / raw human successes | 331,860,902 / 331,860,902; event counts match for every day |
| Clean LogOn rows | 124,409,154 |
| LogOn rows retaining `?` | 3, matching TV3's report (days 8, 15, 30) |
| Red-team rows matched in raw / clean | 735 / 735; 14 of the 749 source rows are absent from raw too |
| Clean schema, values and day/time checks | All 58 partitions passed |
| Local clean staging after import | 0 files; full clean remains in HDFS |
| Host free disk | 10.85 GiB at the final check |
| One-DataNode failure test | Not performed; TV2 b2 |

`pipeline/validate_clean_partition.py` checks schema names/types against raw,
per-day rows against TV3's report, human successful events, physical day/time
consistency, NULL/empty values, `?` and `N/A` markers, authentication types,
counts by event type against raw human successes, and retained red-team matches.
It uses bounded DuckDB memory and does not rerun TV3's full duplicate scan.

Each partition is checked against the Drive SHA-256 before import. The receiver
reads the whole HDFS file back and verifies that same hash before recording a
receipt. A test with an altered snapshot checksum was rejected before accessing
HDFS. Python compilation, shell syntax and diff whitespace checks passed.

## Storage and resource limits

`/lanl/raw/<source>/day=N/data_0.parquet` holds the unchanged five-source raw
snapshot. `/lanl/clean/auth/day=N/data_0.parquet` holds TV3's cleaned auth.
For this supplied snapshot, clean flows/dns/proc/redteam equal raw, so the logical
clean catalog points to their raw directories without duplicating their bytes.
Curated tables stay outside HDFS for the analysis/dashboard workflow.

Clean import uses batches of four download references and two workers. Each
newly downloaded staging file is removed only after QC, HDFS SHA-256 read-back
and atomic receipt recording succeed. Existing local files are retained. This
keeps the full clean layer in HDFS without requiring a third full clean copy
on the host. Each batch reserves 3 GiB after budgeting for the pending replicas
and its downloads. Disk free space is measured on the host, not summed across
DataNode capacity figures.

The cluster is local to one laptop, with a single NameNode and simple
authentication. Two replicas do not protect against losing that laptop's disk.
The UI binds to localhost; HDFS RPC and DataNodes stay inside the Docker network.
Container recreation retains the four named volumes. See the
[runbook](../../docs/hdfs.md) and [shared-store workflow](../../docs/hdfs.md#shared-store-workflow).

## Evidence outside Git

The metadata handoff contains no Parquet or temporary download URLs:

- `raw-manifest.json`, `download-receipts.json`, `raw-summary.json`, `hdfs-load.json`
- `clean-manifest.json`, `clean-import-receipts.json`, `clean-layer-catalog.json`
- `hdfs-b1-raw-checks.json`, `hdfs-b1-raw-fsck.txt`, `hdfs-b1-raw-listing.txt`
- `hdfs-clean-final-checks.json`, `hdfs-clean-guard.json`, `hdfs-clean-fsck.txt`
- `hdfs-b1-dfsadmin.txt`, `hdfs-b1-containers.json`, `hdfs-b1-listing.txt`
- `hdfs-b1-datanodes.jpg`, `hdfs-b1-overview.jpg`

Code is handed off on a branch/PR for team review. Metadata and screenshots
belong with the shared Drive data. TV2 b2 remains the next separate task.
