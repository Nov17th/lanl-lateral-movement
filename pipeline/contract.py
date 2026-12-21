"""Data contracts for the TV3 clean and curated Parquet layers.

Pure Python metadata (stdlib only) declaring columns, DuckDB types, keys,
day ranges, partitioning, nullability rules, invariants, and rule SQL files.
Facts match docs/data_dictionary.md and the actual Parquet schemas built by
pipeline/run_clean_auth.py and pipeline/run_curated.py.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent

DAY_RANGE = (1, 58)
FULL_MSV = "MICROSOFT_AUTHENTICATION_PACKAGE_V1_0"
ALLOWED_AUTH_TYPES = ("N/A", "?", "Kerberos", "NTLM", "Negotiate", FULL_MSV)
ALLOWED_FLOW_COVERAGE = ("full", "partial", "sparse", "none")
ALLOWED_HOST_ROLES = ("server", "workstation", "other")


@dataclass(frozen=True)
class TableContract:
    """Contract specification for a single table in the clean or curated layer."""

    layer: str
    name: str
    rel_path: str
    partitioned_by: tuple[str, ...]
    columns: tuple[tuple[str, str], ...]
    primary_key: tuple[str, ...]
    day_range: tuple[int, int]
    nullable_columns: tuple[str, ...]
    invariants: tuple[str, ...]
    builder: str
    owner: str = "TV3"


CLEAN_TABLES: dict[str, TableContract] = {
    "auth": TableContract(
        layer="clean",
        name="auth",
        rel_path="clean/auth",
        partitioned_by=("day",),
        columns=(
            ("time", "BIGINT"),
            ("src_user", "VARCHAR"),
            ("dst_user", "VARCHAR"),
            ("src_comp", "VARCHAR"),
            ("dst_comp", "VARCHAR"),
            ("auth_type", "VARCHAR"),
            ("logon_type", "VARCHAR"),
            ("auth_orient", "VARCHAR"),
            ("outcome", "VARCHAR"),
            ("day", "BIGINT"),
        ),
        primary_key=(),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Same columns and types as raw auth (with day stored inside each Parquet file).",
            "outcome is 'Success' only.",
            "src_user matches human account pattern U<n>@<domain>.",
            "auth_type and logon_type use 'N/A' for '?' outside LogOn and keep '?' only on LogOn.",
            "auth_type values are in (N/A, ?, Kerberos, NTLM, Negotiate, MICROSOFT_AUTHENTICATION_PACKAGE_V1_0).",
            "No NULL or empty string values.",
            "day = (time - 1) // 86400 + 1 and 1 <= day <= 58.",
            "No exact duplicate rows across all 10 columns within any day.",
            "Every red team step present in raw auth retains a LogOn row in clean auth.",
        ),
        builder="pipeline/run_clean_auth.py",
    ),
}

CURATED_TABLES: dict[str, TableContract] = {
    "flow_coverage": TableContract(
        layer="curated",
        name="flow_coverage",
        rel_path="curated/flow_coverage.parquet",
        partitioned_by=(),
        columns=(
            ("day", "BIGINT"),
            ("flow_rows", "BIGINT"),
            ("ratio_to_full_day", "DOUBLE"),
            ("flow_coverage", "VARCHAR"),
        ),
        primary_key=("day",),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Unique key (day).",
            "No NULL values.",
            "flow_coverage in (full, partial, sparse, none).",
        ),
        builder="pipeline/run_curated.py",
    ),
    "edge_day": TableContract(
        layer="curated",
        name="edge_day",
        rel_path="curated/edge_day",
        partitioned_by=("day",),
        columns=(
            ("day", "BIGINT"),
            ("src_user", "VARCHAR"),
            ("src_comp", "VARCHAR"),
            ("dst_comp", "VARCHAR"),
            ("is_local", "BOOLEAN"),
            ("n_logon", "BIGINT"),
            ("n_ntlm", "BIGINT"),
            ("first_time", "BIGINT"),
            ("last_time", "BIGINT"),
        ),
        primary_key=("day", "src_user", "src_comp", "dst_comp"),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Unique key (day, src_user, src_comp, dst_comp).",
            "No NULL values.",
            "sum(n_logon) equals LogOn row count of clean auth.",
            "is_local equals (src_comp = dst_comp).",
            "Built from clean auth LogOn events only (redteam is never an input).",
        ),
        builder="pipeline/run_curated.py",
    ),
    "host_day": TableContract(
        layer="curated",
        name="host_day",
        rel_path="curated/host_day",
        partitioned_by=("day",),
        columns=(
            ("day", "BIGINT"),
            ("host", "VARCHAR"),
            ("n_logon_out", "BIGINT"),
            ("n_dst_hosts", "BIGINT"),
            ("n_users_out", "BIGINT"),
            ("n_logon_in", "BIGINT"),
            ("n_src_hosts_in", "BIGINT"),
            ("n_users_in", "BIGINT"),
            ("n_flows_out", "BIGINT"),
            ("fanout_smb_rpc", "BIGINT"),
            ("flow_coverage", "VARCHAR"),
        ),
        primary_key=("day", "host"),
        day_range=DAY_RANGE,
        nullable_columns=("n_flows_out", "fanout_smb_rpc"),
        invariants=(
            "Unique key (day, host).",
            "No NULL in key or auth columns.",
            "n_flows_out and fanout_smb_rpc are NULL iff flow_coverage = 'none'.",
            "n_flows_out and fanout_smb_rpc match raw flows recounted per (day, src_comp).",
            "sum(n_flows_out) equals raw flows row count.",
        ),
        builder="pipeline/run_curated.py",
    ),
    "edge": TableContract(
        layer="curated",
        name="edge",
        rel_path="curated/edge.parquet",
        partitioned_by=(),
        columns=(
            ("src_user", "VARCHAR"),
            ("src_comp", "VARCHAR"),
            ("dst_comp", "VARCHAR"),
            ("is_local", "BOOLEAN"),
            ("first_time", "BIGINT"),
            ("first_day", "BIGINT"),
            ("last_day", "BIGINT"),
            ("n_days", "BIGINT"),
            ("n_logon", "BIGINT"),
            ("n_ntlm", "BIGINT"),
        ),
        primary_key=("src_user", "src_comp", "dst_comp"),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Unique key (src_user, src_comp, dst_comp).",
            "No NULL values.",
            "Row count equals distinct (src_user, src_comp, dst_comp) in clean auth LogOn.",
            "sum(n_logon) equals LogOn row count of clean auth.",
            "sum(n_ntlm) equals NTLM LogOn row count of clean auth.",
            "first_day <= last_day, n_days <= last_day - first_day + 1, n_ntlm <= n_logon, n_logon >= n_days.",
            "first_day = (first_time - 1) // 86400 + 1.",
            "is_local equals (src_comp = dst_comp).",
        ),
        builder="pipeline/run_curated.py",
    ),
    "dim_user": TableContract(
        layer="curated",
        name="dim_user",
        rel_path="curated/dim_user.parquet",
        partitioned_by=(),
        columns=(
            ("src_user", "VARCHAR"),
            ("domain", "VARCHAR"),
            ("first_day", "BIGINT"),
            ("last_day", "BIGINT"),
            ("n_active_days", "BIGINT"),
            ("n_logon", "BIGINT"),
            ("n_logon_remote", "BIGINT"),
            ("n_src_hosts", "BIGINT"),
            ("n_dst_hosts", "BIGINT"),
            ("n_ntlm", "BIGINT"),
        ),
        primary_key=("src_user",),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Unique key (src_user).",
            "No NULL values.",
            "Row count equals distinct src_user with a LogOn in clean auth.",
            "sum(n_logon) equals LogOn row count of clean auth.",
        ),
        builder="pipeline/run_curated.py",
    ),
    "dim_host": TableContract(
        layer="curated",
        name="dim_host",
        rel_path="curated/dim_host.parquet",
        partitioned_by=(),
        columns=(
            ("host", "VARCHAR"),
            ("first_day", "BIGINT"),
            ("last_day", "BIGINT"),
            ("n_active_days", "BIGINT"),
            ("n_logon_in", "BIGINT"),
            ("n_users_in", "BIGINT"),
            ("n_src_hosts_in", "BIGINT"),
            ("n_logon_out", "BIGINT"),
            ("n_users_out", "BIGINT"),
            ("n_dst_hosts", "BIGINT"),
            ("n_logon_local", "BIGINT"),
            ("in_auth", "BOOLEAN"),
            ("in_flows", "BOOLEAN"),
            ("role", "VARCHAR"),
        ),
        primary_key=("host",),
        day_range=DAY_RANGE,
        nullable_columns=(),
        invariants=(
            "Unique key (host).",
            "No NULL values.",
            "Row count equals distinct hosts in clean auth LogOn (src or dst) or raw flows (src).",
            "role in (server, workstation, other).",
        ),
        builder="pipeline/run_curated.py",
    ),
}

LAYERS: dict[str, dict[str, TableContract]] = {
    "clean": CLEAN_TABLES,
    "curated": CURATED_TABLES,
}


def schema_hash(columns: Sequence[tuple[str, str]] | Sequence[list[str]]) -> str:
    """Compute a deterministic SHA-256 hash of an ordered (name, type) schema."""
    canonical = json.dumps([[c, t] for c, t in columns], separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def rule_sql_files(layer: str, repo_root: Path = REPO_ROOT) -> list[Path]:
    """Return the ordered list of TV3 SQL rule files belonging to a layer.

    Explicitly excludes TV6 files sharing pipeline/clean/ and pipeline/curated/.
    """
    if layer == "clean":
        return sorted((repo_root / "pipeline" / "clean").glob("auth_*.sql"))
    if layer == "curated":
        return sorted((repo_root / "pipeline" / "curated").glob("0[0-5]_*.sql"))
    raise ValueError(f"Unknown layer: {layer!r} (expected 'clean' or 'curated')")
