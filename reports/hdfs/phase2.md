# HDFS phase 2: raw import verification

Checked: 2026-12-07 17:50 +07

Historical raw-import snapshot. Clean was subsequently loaded and TV2 b1
completed on 2026-12-10; see [the b1 handoff report](tv2-b1.md).

Phase 2 is complete: a local Hadoop 3.4.3 cluster with one NameNode and three
DataNodes stores all five sources of the supplied converted LANL data. Clean
data remains pending TV3 b1. Changes are local on `manh/tv2-hdfs`.

## Imported data

| Source | Parquet files | Rows | Bytes |
|---|---:|---:|---:|
| auth | 58 | 1,051,430,459 | 8,599,327,145 |
| flows | 29 | 129,977,412 | 1,186,126,348 |
| dns | 56 | 40,821,591 | 139,284,980 |
| proc | 58 | 426,045,096 | 1,893,541,807 |
| redteam | 18 | 749 | 19,178 |
| **Total** | **219** | **1,648,275,307** | **11,818,299,458** |

Logical data size is 11.82 GB (11.01 GiB), excluding the second HDFS replica.
Files retain their original `source/day=N/data_0.parquet` layout under `/lanl/raw`.
Row counts come from Parquet metadata; no cleaning or scoring was performed.

## Validation

| Check | Result |
|---|---|
| Running services | NameNode + 3 DataNodes, all healthy |
| Replica setting / observed average | 2 / 2.0 |
| HDFS files / blocks | 219 / 256 |
| Missing / corrupt / under-replicated blocks | 0 / 0 / 0 |
| HDFS fsck | HEALTHY |
| Full read-back SHA-256 | 219/219 match the download receipts |
| Persistent volumes | Day-1 auth survived recreation of all four containers; existing file hash matched |
| Raw permissions | HDFS directories 555, files 444; host mirror also read-only |
| Clean layer | Empty, reserved for TV3 b1 |
| Input checksum guard | Altered receipt rejected before HDFS access; valid sample passed |
| Static checks | Shell syntax, XML parse, Python compilation and git diff checks passed |

The NameNode UI was checked in the browser and shows three in-service DataNodes.
Open [the UI](http://localhost:9870/dfshealth.html#tab-datanode).

## Local evidence

These generated files are kept in the sibling `lanl-data/` directory outside Git:

- `raw-manifest.json`, `download-receipts.json`, `raw-summary.json`
- `hdfs-load.json`, `hdfs-load.log`, `hdfs-final-checks.json`
- `hdfs-fsck.txt`, `hdfs-dfsadmin.txt`, `hdfs-count.txt`, `hdfs-listing.txt`
- `hdfs-containers.json`, `hdfs-sample-after-recreate.json`, `hdfs-receipt-guard.json`

No data files, signed download references, or machine-specific filesystem paths
are included in the Git changes.

## Operation and remaining scope

See [the HDFS runbook](../../docs/hdfs.md) for startup, inspection and shutdown.
All nodes share one laptop disk; the UI capacity total counts that shared
filesystem multiple times. The host had about 38 GiB free at the final check.
This is a simple-auth local cluster with one NameNode and no HA.

Phase 3 still needs the separate one-DataNode failure test and its before/after
evidence. TV2 b1 is fully closed only after TV3 supplies clean data and it is
loaded into `/lanl/clean`.
