# HDFS: start, load and inspect raw and clean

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

`infra/hdfs` loads the repository `.env`, resolves `LANL_OUT` and `LANL_CLEAN` relative to the
repository root if necessary, and calls Docker Compose. When `LANL_CLEAN` is
unset, it uses `<LANL_OUT>/clean`; create that directory before starting HDFS. It also finds the CLI
inside Docker Desktop when an existing terminal has not picked up Docker's PATH.

Each node has a separate persistent named volume. The NameNode startup script
formats only a new, empty volume. It refuses to format a nonempty volume if its
`current/VERSION` marker is missing. Recreating containers preserves these
volumes and the namespace.

## Shared-store workflow

The project's primary HDFS store runs on TV2's laptop. Other team members use
local clean/curated Parquet for development and rerun report/slide measurements
on the primary store as required by the plan. They do not each need to rebuild
HDFS. The local NameNode URL is a UI on the storage laptop, not a network
endpoint for teammates. HDFS RPC/DataNodes run inside Docker; use the CLI in
this runbook to retrieve files.

The standard team data root (`LANL_OUT`) contains `auth/`, `flows/`, `dns/`,
`proc/`, `redteam/`, `clean/` and `curated/`. Clean staging defaults to
`<LANL_OUT>/clean`; curated defaults to `<LANL_OUT>/curated`. Only `LANL_OUT` is
required in `.env.example`. The existing storage laptop uses explicit
`LANL_CLEAN`/`LANL_CURATED` overrides so its sealed raw mirror and separate
staging/analysis directories remain in place. No data relocation is needed.

Use the [group Drive folder](https://drive.google.com/drive/folders/1gABleeMqshVsCyWX6HdyugsPwcM6rDuk)
for source data/handoff packages and
[TV3's clean snapshot](https://drive.google.com/drive/folders/1QiAQFovrH2l3LDBj3sR4fFJTpNN0sm7I)
for `auth/day=1..58/`. Code and compact reports belong in Git; Parquet and
per-run evidence stay outside it. The [B1 report](../reports/hdfs/tv2-b1.md)
records the import and the [B2 report](../reports/hdfs/tv2-b2.md) records the
short DataNode outage test.

## Storage layout

| Local input | HDFS destination | Owner of the preparation step |
|---|---|---|
| `LANL_OUT/auth/day=N/*.parquet` | `/lanl/raw/auth/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/flows/day=N/*.parquet` | `/lanl/raw/flows/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/dns/day=N/*.parquet` | `/lanl/raw/dns/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/proc/day=N/*.parquet` | `/lanl/raw/proc/day=N/` | TV1 converts, TV2 imports |
| `LANL_OUT/redteam/day=N/*.parquet` | `/lanl/raw/redteam/day=N/` | TV1 converts, TV2 imports |
| `LANL_CLEAN/auth/day=N/*.parquet` | `/lanl/clean/auth/day=N/` | TV3 cleans, TV2 verifies and imports |

For the supplied TV3 snapshot, clean `flows`, `dns`, `proc` and `redteam` are
identical to raw. Read them from `/lanl/raw/<source>/`; do not duplicate these
files under `/lanl/clean`. This is a logical mapping, not an HDFS symlink.

Curated tables remain beside the dashboard, outside HDFS, as specified in the
project plan. The raw mount at `/input/raw` is read-only in the NameNode
container; clean staging is mounted read-only at `/input/clean`. HDFS uses
replication **2**, meaning two total replicas per block.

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

## Receive TV3 clean auth

TV3's [clean snapshot on Drive](https://drive.google.com/drive/folders/1QiAQFovrH2l3LDBj3sR4fFJTpNN0sm7I)
contains 58 auth partitions. Keep its inventory (`clean-manifest.json`) and
import receipts beside the raw metadata, outside Git. Each inventory entry pins
the Drive ID, relative path, day, size and source SHA-256. Use the corresponding
version of `reports/clean/auth_clean_by_day.csv` to check expected counts.

The receiver takes a JSON object mapping selected Drive IDs to authenticated
HTTPS download references through stdin. Obtain fresh references from the
connected Drive account; never save them in the repo or paste them into a log.
Pipe that JSON into:

```bash
.venv/bin/python pipeline/receive_clean.py \
  --manifest ../lanl-data/clean-manifest.json \
  --staging ../lanl-data/clean --raw ../lanl-data/raw \
  --stats reports/clean/auth_clean_by_day.csv \
  --evict-staging
```

Supply small batches (four references per invocation on the storage laptop).
The receiver runs at most two workers. It checks Drive size/SHA-256, schema,
per-day rows, successful human accounts, day/time consistency, missing-value
markers, authentication types, event counts against raw, and retained red-team
matches. It uploads each accepted file and reads the entire HDFS copy back to
verify the same SHA-256. These are import acceptance checks; they do not rerun
TV3's full duplicate-detection pipeline.

Receipts are atomically recorded in `clean-import-receipts.json`. With
`--evict-staging`, only local files newly downloaded by that invocation are
removed, after validation and HDFS read-back succeed and the receipt is saved.
Pre-existing files are retained. `LANL_CLEAN` is therefore a temporary staging
cache on TV2's laptop; the complete clean dataset lives in HDFS. Omit this option
when enough disk is available and a full local mirror is desired.

Before each batch the receiver budgets for two replicas of every remaining
partition, the selected download files and a 3 GiB host reserve. Other apps can
consume disk concurrently, so monitor actual free space. On failure, inspect
the last receipts and any unexpected HDFS copy files before resuming; mismatched
existing files are never overwritten. A changed source ID or hash requires
reviewing the previous snapshot first.

After all 58 receipts are present, compare inventory totals with HDFS, run
`fsck`, then seal the clean layer:

```bash
./infra/hdfs exec -T namenode hdfs dfs -count /lanl/clean/auth
./infra/hdfs exec -T namenode hdfs fsck /lanl/clean -files -blocks -locations
./infra/hdfs exec -T namenode hdfs dfs -chmod -R a-w /lanl/clean
```

TV3's build scripts use `<out>/auth`, `<out>/clean` and `<out>/curated` beneath a
common root. TV2's imported raw and clean are separate roots; do not run those
build scripts with the read-only `LANL_OUT` mirror as their writable output.
Use a separate workspace when rebuilding clean or curated.

## Test a short DataNode outage

After completing both imports, run from the repository root:

```bash
.venv/bin/python infra/test_datanode_failure.py \
  --evidence-dir ../lanl-data/tv2-b2 \
  --raw-receipts ../lanl-data/download-receipts.json \
  --clean-receipts ../lanl-data/clean-import-receipts.json \
  --hold-offline-seconds 90
```

Use a fresh evidence directory when repeating the test. The script requires the
277-file project snapshot and four healthy services, selects raw and clean auth
day-1 files with a shared replica-holding DataNode, and compares complete bytes
and SHA-256 before, during and after stopping that node. It preserves the volumes
and restores the node in `finally`, including on a failed read or interruption.
Each sample read has a 90-second timeout. The screenshot hold is capped at 120
seconds and stops early if host free space falls below 3 GiB.

Capture the NameNode UI before the stop, during the screenshot hold, and after
recovery. Also capture Docker's stopped service and the generated command log.
The default dead-node timeout exceeds 10 minutes, so the NameNode can still list
three nodes during this short outage. Use Docker state and the node's last
contact alongside actual read checks; this does not test dead-node expiry or
automatic re-replication. See [TV2 b2 results](../reports/hdfs/tv2-b2.md).

The pinned image's original Log4j configuration writes diagnostics to stdout.
The NameNode mounts `infra/hadoop/log4j.properties` to send them to stderr, so
retry warnings cannot contaminate binary CLI reads. After applying that mount,
recreate the NameNode with `./infra/hdfs up -d --no-deps --wait namenode` and wait
for `hdfs dfsadmin -safemode wait` before testing.

## Resources and shutdown

The NameNode is limited to 2 GiB and each DataNode to 1 GiB. Java heap maxima are
768 MiB and 512 MiB respectively. The loader uses at most two concurrent clients
with 192 MiB heap each inside the NameNode container.

All nodes share one physical laptop disk. HDFS capacity totals add the same
underlying filesystem more than once; use the host's `df -h` for actual free
space. Budget for the raw Parquet mirror, two replicas of raw and clean, and
clean staging. The receiver's eviction option avoids keeping a third full
clean copy on the host.

```bash
./infra/hdfs stop       # stop services, retain containers and data
./infra/hdfs up -d      # start them again
./infra/hdfs down       # remove containers/network, retain named volumes
```

`down -v` removes the named volumes and their HDFS data. The project has one
NameNode without HA, and all four nodes run on one host. The completed short
DataNode outage test is TV2 b2; it is separate from the b1 import checks.

Sources: [Apache HDFS user guide](https://hadoop.apache.org/docs/r3.4.3/hadoop-project-dist/hadoop-hdfs/HdfsUserGuide.html),
[HDFS filesystem shell](https://hadoop.apache.org/docs/r3.4.3/hadoop-project-dist/hadoop-common/FileSystemShell.html).
