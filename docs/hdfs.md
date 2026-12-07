# HDFS: start, load and inspect the raw layer

Run these commands from the repository root. Complete
[the local setup](tv2-setup.md) first, and start Docker Desktop.

## Cluster

```bash
./infra/hdfs up -d --wait --wait-timeout 120
./infra/hdfs ps
./infra/hdfs exec -T namenode hdfs dfsadmin -report
```

The cluster has one NameNode and three DataNodes, using the pinned Apache
Hadoop 3.4.3 image from `.env`. Docker selects its native ARM64 image on Apple
Silicon. `volume-init` is a one-time directory-permission initializer; it exits
after preparing the four volumes and is not a fifth Hadoop node.

Open the [NameNode UI](http://localhost:9870/). It should show three live
DataNodes. The UI binds to `127.0.0.1` only. HDFS RPC (`namenode:9000`) and
DataNode ports are reachable inside the Compose network, not directly from the
Mac. Use the CLI below to retrieve files rather than following internal
DataNode download links from a host browser.

`infra/hdfs` loads the repository `.env`, resolves `LANL_OUT` relative to the
repository root if necessary, and calls Docker Compose. It also finds the CLI
inside Docker Desktop when an existing terminal has not picked up Docker's PATH.

Each node has a separate persistent named volume. The NameNode startup script
formats only a new, empty volume. It refuses to format a nonempty volume if its
`current/VERSION` marker is missing. Recreating containers preserves these
volumes and the namespace.

## Storage layout

| Local input | HDFS destination | Owner of the preparation step |
|---|---|---|
| `LANL_OUT/auth/day=N/*.parquet` | `/lanl/raw/auth/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/flows/day=N/*.parquet` | `/lanl/raw/flows/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/dns/day=N/*.parquet` | `/lanl/raw/dns/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/proc/day=N/*.parquet` | `/lanl/raw/proc/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/redteam/day=N/*.parquet` | `/lanl/raw/redteam/day=N/` | TV1 converts, TV2 imports |
| TV3's clean output | `/lanl/clean/` | Pending TV3 b1 |

Curated tables remain beside the dashboard, outside HDFS, as specified in the
project plan. The raw mount at `/input/raw` is read-only in the NameNode
container. HDFS uses replication **2**, meaning two total replicas per block.

## Import and validate

The Drive inventory and download receipts are stored outside Git in the sibling
`lanl-data/` directory. The inventory records each file's ID, source, day and
expected byte size. `pipeline/download_references.py` materializes authenticated
download references supplied by the Drive connector through stdin; it does not
save or log signed download URLs. It checks file sizes and the Parquet envelope,
writes atomically, and records local SHA-256 checksums in `download-receipts.json`.

After all inventoried files are present:

```bash
.venv/bin/python pipeline/load_raw.py \
  --manifest ../lanl-data/raw-manifest.json \
  --out ../lanl-data/raw \
  --report ../lanl-data/hdfs-load.json \
  --seal
```

The loader checks every selected local file against its download receipt's ID,
size and SHA-256, and checks its Parquet row count before uploading. It skips an
existing HDFS file of the expected size, refuses to
overwrite a differently sized file, and reads every selected HDFS file back to
compare its SHA-256 with the local original. Re-running it verifies existing
files as well. It also refuses unexpected files in HDFS raw, including abandoned
copy files, so an interrupted upload can be inspected before retrying.

`--seal` is allowed only for the complete inventory. It removes write bits from
the HDFS raw tree after successful verification. The administrative HDFS user
can deliberately change permissions later; this is a local simple-auth cluster,
not a Kerberos deployment. The source Parquet is preserved byte-for-byte; clean
data is a separate handoff and must not replace raw.

For a small first test, omit `--seal` and select a source/day:

```bash
.venv/bin/python pipeline/load_raw.py \
  --manifest ../lanl-data/raw-manifest.json \
  --out ../lanl-data/raw --sources auth --days 1 \
  --report ../lanl-data/hdfs-sample.json
```

Inspect the loaded data:

```bash
./infra/hdfs exec -T namenode hdfs getconf -confKey dfs.replication
./infra/hdfs exec -T namenode hdfs dfs -count /lanl/raw
./infra/hdfs exec -T namenode hdfs dfs -ls /lanl/raw/auth/day=1
./infra/hdfs exec -T namenode hdfs fsck /lanl/raw -files -blocks -locations
```

To read a small file back onto the host for analysis:

```bash
./infra/hdfs exec -T namenode hdfs dfs -cat \
  /lanl/raw/redteam/day=2/data_0.parquet > ../lanl-data/redteam-day2.parquet
```

## Resources and shutdown

The NameNode is limited to 2 GiB and each DataNode to 1 GiB. Java heap maxima are
768 MiB and 512 MiB respectively. The loader uses at most two concurrent clients
with 192 MiB heap each inside the NameNode container.

All nodes share one physical laptop disk. HDFS capacity totals add the same
underlying filesystem more than once; use the host's `df -h` for actual free
space. Budget for both the local Parquet mirror and the two HDFS replicas.

```bash
./infra/hdfs stop       # stop services, retain containers and data
./infra/hdfs up -d      # start them again
./infra/hdfs down       # remove containers/network, retain named volumes
```

`down -v` removes the named volumes and their HDFS data. The project has one
NameNode without HA, and all four nodes run on one host. Phase 3's single
DataNode failure test is separate from phase 2's load and persistence checks.

Sources: [Apache HDFS user guide](https://hadoop.apache.org/docs/r3.4.3/hadoop-project-dist/hadoop-hdfs/HdfsUserGuide.html),
[HDFS filesystem shell](https://hadoop.apache.org/docs/r3.4.3/hadoop-project-dist/hadoop-common/FileSystemShell.html).
