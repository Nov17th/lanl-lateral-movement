# TV2: local environment setup

Phase 1 prepares a checkout, Python, Docker and data locations. It does not load
LANL data, build the HDFS cluster, or implement V1/V9.

## Repository and Python

TV2's work is consolidated on `manh-dev`, including the HDFS setup, outage
checks, data catalog and reference tables. Submit changes for team review
before merging into `main`.
Follow [CONTRIBUTING.md](../CONTRIBUTING.md).

Use Python 3.11 or newer. On this machine, a Python 3.12 environment has already
been created in `.venv`, with the exact versions in `requirements.txt`.
It uses the Python runtime bundled with Codex. If that runtime is removed,
recreate `.venv` with a standalone Python 3.11+ installation.

To create the environment on another machine:

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
```

Run the commands below from the repository root whenever opening a new terminal:

```bash
source .venv/bin/activate
set -a
source .env
set +a
python infra/check_environment.py
```

`set -a` exports the variables loaded from `.env` so Python and Docker can read
them. `.env` and `.venv/` are already ignored by Git.

## Data locations

The local `.env` has already been created. On a new machine, copy `.env.example`
to `.env` once, then adjust paths for that machine. Do not overwrite an existing
`.env` without checking it first.

The default layout keeps all data outside the repository:

```text
Project/
  lanl-lateral-movement/       # Git checkout and code
    .env                      # local paths, ignored by Git
    .venv/                    # local Python, ignored by Git
  lanl-data/                  # outside the Git checkout
    raw/                      # unchanged converted Parquet from TV1
    clean/                    # TV3 b1 output, kept separate
    curated/                  # derived tables for analysis and dashboard
```

Create the directories on a new machine with:

```bash
mkdir -p ../lanl-data/raw ../lanl-data/clean ../lanl-data/curated
```

`LANL_OUT` points to the directory containing the source directories `auth/`,
`flows/`, `dns/`, `proc/`, `redteam/`. With the default layout, the first auth
partition will be `../lanl-data/raw/auth/day=1/data_0.parquet`.
Do not place another `out/` directory between `raw/` and `auth/`.

`LANL_CLEAN` is the clean import staging directory; `LANL_CURATED` holds tables
for analysis and the dashboard. Converted Parquet is not automatically clean
data: use TV3's supplied clean output. The HDFS receiver can evict verified
staging files to save disk, so this directory need not contain a full mirror.
Original compressed LANL downloads, if needed later, must also stay outside the
repository. See [the HDFS runbook](hdfs.md) for the separate raw/clean paths.

## Docker on Apple Silicon

Install the Apple Silicon edition from the
[official Docker Desktop instructions](https://docs.docker.com/desktop/setup/install/mac-install/).
Start Docker Desktop and wait for its engine to be ready.

Then check:

```bash
docker --version
docker compose version
docker info
docker run --rm hello-world
```

The last command downloads a small test image and verifies container execution;
it does not start HDFS. If `docker` is not found in an existing terminal after
installation, open a new terminal or temporarily add the application binaries:

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
```

The development machine has an Apple M5, ARM64, and 16 GiB physical RAM.
The project plan estimates about 50 GB of disk and 6 GB of available RAM for
HDFS. Check current memory pressure and free disk again before loading data;
Python, downloaded files and the Docker VM also consume host resources.

## Hadoop image for phase 2

Use the official Apache image from **GHCR**:

```text
ghcr.io/apache/hadoop:3.4.3@sha256:2913159244f766a2e4acf370c3cef7a5c0292989b0085e66bc870ba27d576b57
```

The registry manifest was checked on 2026-12-07. It includes:

| Platform | Platform manifest digest |
|---|---|
| linux/arm64 | `sha256:83fe8f637e0d6c8e87c9a9a2e458fcb000d187f602543f27b81fd8aac2ad5616` |
| linux/amd64 | `sha256:72dfcafcea348eec7cbc044036bc6a2e8e2092f5960931e91c0c71e5d8cc9e17` |

This verifies architecture availability only. Hadoop startup, its configuration
and reading/writing HDFS still need to be tested in phase 2. Docker Hub's
`apache/hadoop:3.4.3` currently lists AMD64; do not substitute it for this GHCR
reference on an ARM machine.

Sources: [Apache package version](https://github.com/apache/hadoop/pkgs/container/hadoop/723741974?tag=3.4.3),
[Docker Hub tags](https://hub.docker.com/r/apache/hadoop/tags).

## Next handoff

Phase 2 creates the 1 NameNode + 3 DataNode cluster with replication 2 and loads
the raw layer. Loading clean data waits for TV3 b1. Do not run `convert` against
the supplied Parquet directory: conversion is unnecessary for those files and
the existing converter replaces its target source directory.
