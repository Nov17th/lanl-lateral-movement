"""Bounded local-Parquet queries for the V2 and V4 dashboards."""

import os
from pathlib import Path

import duckdb
import pandas as pd

HUMAN_SUCCESS = """a.outcome = 'Success' AND NOT (
    a.src_user LIKE '%$@%' OR a.src_user LIKE 'SYSTEM@%'
    OR a.src_user LIKE 'ANONYMOUS LOGON@%' OR a.src_user LIKE 'LOCAL SERVICE@%'
    OR a.src_user LIKE 'NETWORK SERVICE@%' OR a.src_user = '?')"""


def data_root() -> Path:
    """Use LANL_OUT when set; otherwise use the local, ignored data directory."""
    return Path(os.environ.get("LANL_OUT") or "data").expanduser().resolve()


def available_days(root: Path) -> list[int]:
    base = root / "clean" / "auth"
    days = []
    for path in base.glob("day=*"):
        try:
            day = int(path.name.removeprefix("day="))
        except ValueError:
            continue
        if path.is_dir() and 1 <= day <= 58 and any(path.glob("*.parquet")):
            days.append(day)
    return sorted(set(days))


def auth_files(root: Path, start: int, end: int) -> list[str]:
    return [str(file.resolve()) for day in available_days(root) if start <= day <= end
            for file in sorted((root / "clean" / "auth" / f"day={day}").glob("*.parquet"))]


def entities(root: Path, entity_type: str) -> list[str]:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    filename, field = ("dim_user.parquet", "src_user") if entity_type == "user" else ("dim_host.parquet", "host")
    with duckdb.connect() as con:
        return [row[0] for row in con.execute(f"SELECT {field} FROM read_parquet(?) WHERE {field} IS NOT NULL ORDER BY 1", [str(root / 'curated' / filename)]).fetchall()]


def hourly_counts(root: Path, entity_type: str, ids: list[str], start: int, end: int) -> pd.DataFrame:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    if not ids:
        return pd.DataFrame(columns=["entity", "hour", "login_count"])
    column = "src_user" if entity_type == "user" else "dst_comp"
    files = auth_files(root, start, end)
    missing = set(range(start, end + 1)) - set(available_days(root))
    counts = {}
    if files:
        with duckdb.connect() as con:
            selected = pd.DataFrame({"entity": ids})
            con.register("selected", selected)
            rows = con.execute(f"""
                SELECT a.{column}, ((a.time - 1) // 3600) % 24 AS hour, count(*)
                FROM read_parquet(?, hive_partitioning=true) a
                JOIN selected s ON a.{column} = s.entity
                WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS} AND a.day BETWEEN ? AND ?
                GROUP BY 1, 2
            """, [files, start, end]).fetchall()
        counts = {(entity, hour): count for entity, hour, count in rows}
    # A missing partition makes the combined total unknown for every hour.
    return pd.DataFrame([(entity, hour, None if missing else counts.get((entity, hour), 0))
                         for entity in ids for hour in range(24)], columns=["entity", "hour", "login_count"])


def profile(root: Path, entity_type: str, entity_id: str, start: int, end: int, limit: int = 5000) -> tuple[pd.DataFrame, bool]:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    files = auth_files(root, start, end)
    if not files:
        return pd.DataFrame(), False
    edge = root / "curated" / "edge.parquet"
    predicate = "a.src_user = ?" if entity_type == "user" else "(a.src_comp = ? OR a.dst_comp = ?)"
    args = [str(edge), files, start, end, entity_id] + ([entity_id] if entity_type == "host" else []) + [limit + 1]
    with duckdb.connect() as con:
        result = con.execute(f"""
            WITH first_seen AS (
                SELECT src_user, dst_comp, min(first_time) AS first_time
                FROM read_parquet(?) GROUP BY src_user, dst_comp
            )
            SELECT a.time AS time_seconds, a.src_user AS user_id,
                   a.src_comp AS source_host, a.dst_comp AS dest_host,
                   CASE WHEN f.first_time IS NULL THEN NULL ELSE a.time = f.first_time END AS first_observed
            FROM read_parquet(?, hive_partitioning=true) a
            LEFT JOIN first_seen f ON a.src_user = f.src_user AND a.dst_comp = f.dst_comp
            WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS} AND a.day BETWEEN ? AND ? AND {predicate}
            ORDER BY a.time, a.src_user, a.src_comp, a.dst_comp LIMIT ?
        """, args).df()
    return result.iloc[:limit].copy(), len(result) > limit
