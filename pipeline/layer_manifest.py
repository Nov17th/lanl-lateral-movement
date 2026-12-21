#!/usr/bin/env python3
"""Write manifests for the TV3 clean and curated Parquet layers.

    python pipeline/layer_manifest.py --out <LANL_OUT> --layer {clean,curated,all}
        [--lineage-dir reports/lineage] [--no-lineage-copy]

Writes <out>/clean/_manifest.json and/or <out>/curated/_manifest.json containing:
  - git commit and dirty flag
  - UTC creation timestamp
  - sha256 of each TV3 rule .sql file used by the layer
  - per table: DuckDB schema, schema hash, rows per day (from Parquet metadata,
    no full data scan), and per-file size + Parquet footer sha256
  - for curated: the fingerprint of the clean manifest it was built from

Also writes a sanitized counts-only copy (no absolute paths, no per-file map)
to reports/lineage/{clean,curated}_manifest.json unless --no-lineage-copy is set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.contract import LAYERS, TableContract, rule_sql_files, schema_hash  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_LINEAGE_DIR = REPO_ROOT / "reports" / "lineage"
_DAY_DIR_RE = re.compile(r"day=(\d+)")


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


def sha256_file(path: Path) -> str:
    """Compute the SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parquet_footer_sha256(path: Path) -> str:
    """Compute the SHA-256 hex digest of a Parquet file's footer + trailer.

    Reads only the trailing footer bytes (typically a few KB), independent of
    filesystem mtime, catching in-place Parquet rewrites even when row counts
    and schemas stay identical.
    """
    size = path.stat().st_size
    if size < 8:
        raise ValueError(f"Not a valid Parquet file (too small: {size} bytes): {path.name}")
    with open(path, "rb") as f:
        f.seek(size - 8)
        trailer = f.read(8)
        if trailer[4:] != b"PAR1":
            raise ValueError(f"Not a valid Parquet file (missing PAR1 magic): {path.name}")
        footer_len = struct.unpack("<I", trailer[:4])[0]
        total_tail = footer_len + 8
        if total_tail > size:
            raise ValueError(f"Not a valid Parquet file (corrupt footer length {footer_len}): {path.name}")
        f.seek(size - total_tail)
        footer_bytes = f.read(total_tail)
    return hashlib.sha256(footer_bytes).hexdigest()


def _duckdb_schema(con: duckdb.DuckDBPyConnection, path: Path) -> list[list[str]]:
    rows = con.execute(
        f"DESCRIBE SELECT * FROM read_parquet('{_sql_path(path)}', hive_partitioning=false)"
    ).fetchall()
    return [[r[0], r[1]] for r in rows]


def _arrow_schema_key(schema_arrow: Any) -> str:
    return repr([(f.name, str(f.type)) for f in schema_arrow])


def inspect_table(out: Path | str, contract: TableContract, con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Inspect one table using Parquet metadata and footer hashes only (no full scan)."""
    out = Path(out)
    target = out / contract.rel_path

    if contract.partitioned_by == ("day",):
        if not target.is_dir():
            return {"rel_path": contract.rel_path, "partitioned_by": list(contract.partitioned_by), "missing": True}
        day_dirs: list[tuple[int, Path]] = []
        for p in target.iterdir():
            if p.is_dir() and (m := _DAY_DIR_RE.fullmatch(p.name)):
                day_dirs.append((int(m.group(1)), p))
        day_dirs.sort(key=lambda pair: pair[0])

        files: dict[str, dict[str, Any]] = {}
        rows_by_day_int: dict[int, int] = {}
        unique_arrow_schemas: dict[str, list[list[str]]] = {}
        day_schemas: dict[int, set[str]] = {}
        total_bytes = 0

        for day, ddir in day_dirs:
            parquets = sorted(p for p in ddir.iterdir() if p.is_file() and p.suffix == ".parquet")
            if not parquets:
                continue
            day_rows = 0
            day_keys: set[str] = set()
            for pf_path in parquets:
                pf = pq.ParquetFile(pf_path)
                nrows = int(pf.metadata.num_rows)
                skey = _arrow_schema_key(pf.schema_arrow)
                if skey not in unique_arrow_schemas:
                    unique_arrow_schemas[skey] = _duckdb_schema(con, pf_path)
                day_keys.add(schema_hash(unique_arrow_schemas[skey]))
                fsize = int(pf_path.stat().st_size)
                fhash = parquet_footer_sha256(pf_path)
                rel_key = f"day={day}/{pf_path.name}"
                files[rel_key] = {
                    "day": day,
                    "rows": nrows,
                    "size_bytes": fsize,
                    "footer_sha256": fhash,
                }
                day_rows += nrows
                total_bytes += fsize
            rows_by_day_int[day] = day_rows
            day_schemas[day] = day_keys

        if not files:
            return {"rel_path": contract.rel_path, "partitioned_by": list(contract.partitioned_by), "missing": True}

        days = sorted(rows_by_day_int)
        rows_by_day = {str(d): rows_by_day_int[d] for d in days}
        distinct_duckdb_schemas = {schema_hash(s): s for s in unique_arrow_schemas.values()}

        if len(distinct_duckdb_schemas) == 1:
            only_hash, only_schema = next(iter(distinct_duckdb_schemas.items()))
            table_info: dict[str, Any] = {
                "rel_path": contract.rel_path,
                "partitioned_by": list(contract.partitioned_by),
                "schema": only_schema,
                "schema_hash": only_hash,
                "schema_consistent": True,
                "total_rows": sum(rows_by_day_int.values()),
                "n_days": len(days),
                "days": days,
                "rows_by_day": rows_by_day,
                "n_files": len(files),
                "total_bytes": total_bytes,
                "files": files,
            }
        else:
            schema_by_day = {str(d): sorted(day_schemas[d]) for d in days}
            canonical = json.dumps(schema_by_day, sort_keys=True, separators=(",", ":"))
            combined_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            first_day = days[0]
            first_hash = sorted(day_schemas[first_day])[0]
            table_info = {
                "rel_path": contract.rel_path,
                "partitioned_by": list(contract.partitioned_by),
                "schema": distinct_duckdb_schemas[first_hash],
                "schema_hash": combined_hash,
                "schema_consistent": False,
                "schema_by_day": schema_by_day,
                "total_rows": sum(rows_by_day_int.values()),
                "n_days": len(days),
                "days": days,
                "rows_by_day": rows_by_day,
                "n_files": len(files),
                "total_bytes": total_bytes,
                "files": files,
            }
        return table_info

    # Single-file table
    if not target.is_file():
        return {"rel_path": contract.rel_path, "partitioned_by": [], "missing": True}

    pf = pq.ParquetFile(target)
    nrows = int(pf.metadata.num_rows)
    schema = _duckdb_schema(con, target)
    fsize = int(target.stat().st_size)
    fhash = parquet_footer_sha256(target)
    return {
        "rel_path": contract.rel_path,
        "partitioned_by": [],
        "schema": schema,
        "schema_hash": schema_hash(schema),
        "schema_consistent": True,
        "total_rows": nrows,
        "n_days": None,
        "days": None,
        "rows_by_day": None,
        "n_files": 1,
        "total_bytes": fsize,
        "files": {
            target.name: {
                "rows": nrows,
                "size_bytes": fsize,
                "footer_sha256": fhash,
            }
        },
    }


def git_info(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Return current git HEAD commit hash and dirty status (or None if unavailable)."""
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True, stderr=subprocess.DEVNULL
        ).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=repo_root, text=True, stderr=subprocess.DEVNULL
        )
        return {"commit": commit, "dirty": bool(status.strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def compute_fingerprint(manifest_body: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint excluding created_utc and git metadata."""
    payload = {
        "layer": manifest_body["layer"],
        "rules_sql": manifest_body["rules_sql"],
        "upstream": manifest_body["upstream"],
        "tables": manifest_body["tables"],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_upstream(out: Path, layer: str) -> dict[str, Any]:
    if layer != "curated":
        return {}
    clean_manifest_path = out / "clean" / "_manifest.json"
    if not clean_manifest_path.is_file():
        print(
            f"WARNING: {clean_manifest_path.name} not found under clean/; "
            "recording clean_manifest_fingerprint = null",
            file=sys.stderr,
        )
        return {"clean_manifest_fingerprint": None}
    try:
        data = json.loads(clean_manifest_path.read_text(encoding="utf-8"))
        return {"clean_manifest_fingerprint": data.get("fingerprint")}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARNING: could not read clean manifest ({exc}); recording null", file=sys.stderr)
        return {"clean_manifest_fingerprint": None}


def build_manifest(out: Path | str, layer: str, *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Build the manifest dict for a layer without writing any files."""
    if layer not in LAYERS:
        raise ValueError(f"Unknown layer: {layer!r} (expected 'clean' or 'curated')")
    out = Path(out)
    sql_files = rule_sql_files(layer, repo_root)
    rules_sql = {
        p.relative_to(repo_root).as_posix(): sha256_file(p)
        for p in sql_files
    }
    upstream = _load_upstream(out, layer)

    tables: dict[str, dict[str, Any]] = {}
    with duckdb.connect() as con:
        for name, contract in LAYERS[layer].items():
            info = inspect_table(out, contract, con)
            if info.get("missing"):
                raise FileNotFoundError(
                    f"Cannot build {layer} manifest: missing table '{name}' at {contract.rel_path}"
                )
            tables[name] = info

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "layer": layer,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": git_info(repo_root),
        "rules_sql": rules_sql,
        "upstream": upstream,
        "tables": tables,
    }
    manifest["fingerprint"] = compute_fingerprint(manifest)
    return manifest


def counts_only_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Strip per-file details to produce a sanitized lineage copy for reports/lineage/."""
    table_keys = (
        "rel_path",
        "partitioned_by",
        "schema",
        "schema_hash",
        "schema_consistent",
        "total_rows",
        "n_days",
        "days",
        "rows_by_day",
        "n_files",
        "total_bytes",
    )
    sanitized_tables: dict[str, dict[str, Any]] = {}
    for name, info in manifest["tables"].items():
        entry = {k: info[k] for k in table_keys if k in info}
        if "schema_by_day" in info:
            entry["schema_by_day"] = info["schema_by_day"]
        sanitized_tables[name] = entry

    return {
        "schema_version": manifest["schema_version"],
        "layer": manifest["layer"],
        "created_utc": manifest["created_utc"],
        "git": manifest["git"],
        "rules_sql": manifest["rules_sql"],
        "upstream": manifest["upstream"],
        "tables": sanitized_tables,
        "fingerprint": manifest["fingerprint"],
    }


def write_manifest(
    out: Path | str,
    layer: str,
    *,
    lineage_dir: Path | str | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Build and write <out>/<layer>/_manifest.json and optional counts-only lineage copy."""
    out = Path(out)
    manifest = build_manifest(out, layer, repo_root=repo_root)
    manifest_path = out / layer / "_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    if lineage_dir is not None:
        ldir = Path(lineage_dir)
        ldir.mkdir(parents=True, exist_ok=True)
        lineage_path = ldir / f"{layer}_manifest.json"
        lineage_path.write_text(
            json.dumps(counts_only_manifest(manifest), indent=2) + "\n", encoding="utf-8"
        )
    return manifest


def print_manifest_summary(manifest: dict[str, Any]) -> None:
    """Print a short summary of a written manifest."""
    layer = manifest["layer"]
    print(f"Manifest written for layer '{layer}' (fingerprint: {manifest['fingerprint']})")
    for name, info in manifest["tables"].items():
        days_part = f", {info['n_days']} day(s)" if info.get("n_days") is not None else ""
        print(f"  {name:<15} {info['total_rows']:>13,} rows{days_part}  schema={info['schema_hash'][:12]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--layer", choices=("clean", "curated", "all"), default="all", help="layer to manifest")
    ap.add_argument("--lineage-dir", default=str(DEFAULT_LINEAGE_DIR),
                    help="directory for counts-only manifest copies (default: reports/lineage)")
    ap.add_argument("--no-lineage-copy", action="store_true", help="skip writing reports/lineage copy")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")

    layers = ("clean", "curated") if args.layer == "all" else (args.layer,)
    lineage_dir = None if args.no_lineage_copy else args.lineage_dir
    for layer in layers:
        m = write_manifest(args.out, layer, lineage_dir=lineage_dir)
        print_manifest_summary(m)


if __name__ == "__main__":
    main()
