# TV2 b2: reads during a one-DataNode outage

Checked: 2026-12-10, 22:21–22:23 (+07). Result: **PASS**.

Stopping `datanode1` left raw and clean auth readable from their remaining
replicas. Both complete files matched their recorded byte counts and SHA-256
before the stop, during the outage and after recovery. The cluster was restored
to three healthy DataNodes and replication 2, with all 277 files unchanged.

## Selected files and actual reads

The test inspected block locations before stopping a node. Each sample has one
block and two replicas; `datanode1` held a replica of both samples.

| Sample | Bytes | Replica locations before stop | Available replica during stop |
|---|---:|---|---|
| `/lanl/raw/auth/day=1/data_0.parquet` | 119,782,536 | datanode1, datanode3 | datanode3 |
| `/lanl/clean/auth/day=1/data_0.parquet` | 59,838,119 | datanode1, datanode2 | datanode2 |

| Read | Before | Node stopped | After recovery |
|---|---|---|---|
| Raw size and SHA-256 | PASS, 2.139 s | PASS, 2.157 s | PASS, 2.534 s |
| Clean size and SHA-256 | PASS, 1.791 s | PASS, 1.901 s | PASS, 2.297 s |

These times include CLI startup and checksum verification; they are not a
storage performance benchmark. Expected hashes:

```text
raw   93ca1e17cf6eba89a115725f98c78015a4866d3de2c42fc10d2504ea473be0c9
clean 202988b813e1335f54ef7f695e112021a4b625c9797bd8d0241682219bc0535a
```

`docker compose stop` completed at 22:21:17. Both offline reads completed at
22:21:21–22:21:23 while Docker reported `datanode1` exited and the other three
services running. For both files, client diagnostics record an unsuccessful
connection to `datanode1:9866` followed by a successful full-file read. Only
`datanode3` had the other raw replica and only `datanode2` had the other clean
replica. The test held the node stopped for another 90 seconds for screenshots;
the node was confirmed healthy again at 22:23:01.

## Recovery

| Check after recovery | Result |
|---|---|
| NameNode / DataNodes | 1 / 3, all running and healthy |
| Files / logical bytes | 277 / 15,797,442,731, unchanged |
| Validated blocks | 314 |
| Actual average replication | 2.0 |
| Missing / corrupt / under-replicated blocks | 0 / 0 / 0 |
| Over-replicated / mis-replicated blocks | 0 / 0 |
| HDFS fsck | HEALTHY |
| Post-recovery full-file reads | 2/2 size and SHA-256 matches |
| Free host disk | 11.66 GiB at completion |

No data was removed, no replication factor or heartbeat setting was changed,
and no persistent volume was recreated or deleted during the outage test.

## NameNode UI interpretation and test limits

This is a short DataNode outage and client-replica-read test. The heartbeat
interval remains 3 seconds and the NameNode heartbeat recheck interval remains
300,000 ms. The default timeout for declaring a node dead is over 10 minutes;
see [Apache's HDFS architecture documentation](https://hadoop.apache.org/docs/r3.4.3/hadoop-project-dist/hadoop-hdfs/HdfsDesign.html#Data_Disk_Failure.2C_Heartbeats_and_Re-Replication).

The NameNode therefore continued listing three live nodes during the short
outage. Its cached replication figure did not mean both physical replicas were
available then. The offline UI screenshot shows an increasing last-contact age
for datanode1, while the Docker screenshot/status proves that it was stopped.
This test does not claim to verify dead-node expiry, automatic re-replication,
NameNode HA or survival of losing the laptop's physical disk.

## Logging fix found by the test

The first attempt stopped and automatically restored the node, but rejected the
raw read's checksum. The pinned image's default Log4j configuration sends INFO
and WARN diagnostics to stdout. A client retry warning was mixed into the
binary `hdfs dfs -cat` stream, making that stream differ from the Parquet bytes.

`infra/hadoop/log4j.properties`, mounted into the NameNode container, directs
diagnostics to stderr. The NameNode container was recreated with its existing
volume and allowed to exit safemode before the successful rerun. Both retry
warnings now appear in the separate stderr logs and all six payload checks
pass. The initial rejected test evidence is retained separately outside Git.

## Reproduce and hand off

Run [the documented command](../../docs/hdfs.md#test-a-short-datanode-outage).
`infra/test_datanode_failure.py` selects the shared replica-holding node, saves
the three stages, bounds each file read to 90 seconds and restores the stopped
node in a `finally` block. A new evidence directory preserves earlier results.

Generated evidence stays outside Git in `lanl-data/tv2-b2/`:

- `result.json`, `test-plan.json`, `readbacks.jsonl`, `read-commands.txt`
- Before/offline/offline-end/after container states and `dfsadmin` reports
- Before/after `fsck`, counts and all six read stderr logs
- `before-datanodes.jpg`, `offline-datanodes.jpg`, `after-datanodes.jpg`
- `offline-docker.png`, `after-docker.png`, `offline-read-log.png`, `after-read-log.png`
- Stop and restore command outputs

The images of read commands show the generated execution log in TextEdit.
The machine-readable receipts contain timestamps, sizes and hashes for each
actual read. Screenshots, receipts and the initial rejected attempt are packaged
for Drive; code, instructions and this report are versioned in Git.
