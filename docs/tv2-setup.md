# TV2: local environment setup

Phase 1 prepares a checkout, Python, Docker and data locations. It does not load
LANL data, build the HDFS cluster, or implement V1/V9.

## Repository and Python

Follow [CONTRIBUTING.md](../CONTRIBUTING.md) and submit changes for team review
before merging into `main`.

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

The standard team layout keeps raw sources at the top of `LANL_OUT`, with
`clean/` and `curated/` inside that same root:

```text
Project/
  lanl-lateral-movement/       # code, .env and .venv; no dataset files
  lanl-data/                  # LANL_OUT
    auth/day=N/*.parquet
    flows/                    # plus dns/, proc/, redteam/
    clean/auth/day=N/*.parquet
    curated/                  # TV3 products; tv2/ holds V1/V9 products
```

On a new machine use `LANL_OUT=../lanl-data` in `.env` and create:

```bash
mkdir -p ../lanl-data/clean ../lanl-data/curated
```

`LANL_CLEAN` and `LANL_CURATED` are optional. When unset, the HDFS wrapper uses
`<LANL_OUT>/clean`, and V1/V9 read `<LANL_OUT>/curated/tv2/`. The environment
check requires `LANL_OUT`; it checks the optional overrides only when set.

The existing TV2 storage laptop keeps a split layout using explicit values:

```dotenv
LANL_OUT=../lanl-data/raw
LANL_CLEAN=../lanl-data/clean
LANL_CURATED=../lanl-data/curated
```

Keep that existing `.env` and all data in place. The overrides preserve the
read-only raw mirror and the separate clean staging/curated locations. On this
profile, do not run the team's clean/curated builders against the sealed raw
root; use a separate common-root workspace when rebuilding.

Converted Parquet is not automatically clean data: receive TV3's clean output.
The HDFS receiver can evict verified staging files, so `LANL_CLEAN` may be empty
while HDFS retains the full clean layer. Original LANL archives also stay
outside Git. See [the HDFS runbook](hdfs.md).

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
