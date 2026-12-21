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
    """Use LANL_OUT when set; otherwise use this repository's data directory."""
    return Path(os.environ.get("LANL_OUT") or Path(__file__).resolve().parents[1] / "data").expanduser().resolve()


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


def entities(root: Path, entity_type: str, now: int) -> list[str]:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    if now <= 0:
        return []
    edge = str(root / "curated" / "edge.parquet")
    with duckdb.connect() as con:
        if entity_type == "user":
            rows = con.execute("SELECT DISTINCT src_user FROM read_parquet(?) WHERE first_time <= ? ORDER BY 1", [edge, now]).fetchall()
        else:
            rows = con.execute("SELECT DISTINCT host FROM (SELECT src_comp AS host FROM read_parquet(?) WHERE first_time <= ? UNION ALL SELECT dst_comp AS host FROM read_parquet(?) WHERE first_time <= ?) ORDER BY 1", [edge, now, edge, now]).fetchall()
        return [row[0] for row in rows if row[0] is not None]


def hourly_counts(root: Path, entity_type: str, ids: list[str], start: int, end: int, now: int | None = None) -> pd.DataFrame:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    if not ids:
        return pd.DataFrame(columns=["entity", "hour", "login_count"])
    column = "src_user" if entity_type == "user" else "dst_comp"
    now = min(end * 86400, end * 86400 if now is None else now)
    end = min(end, (now - 1) // 86400 + 1) if now > 0 else 0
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
                WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS} AND a.day BETWEEN ? AND ? AND a.time <= ?
                GROUP BY 1, 2
            """, [files, start, end, now]).fetchall()
        counts = {(entity, hour): count for entity, hour, count in rows}
    # A missing partition makes the combined total unknown for every hour.
    return pd.DataFrame([(entity, hour, None if missing or end < start or (start - 1) * 86400 + hour * 3600 + 1 > now else counts.get((entity, hour), 0))
                         for entity in ids for hour in range(24)], columns=["entity", "hour", "login_count"])


def profile(root: Path, entity_type: str, entity_id: str, start: int, end: int, limit: int = 5000, now: int | None = None) -> tuple[pd.DataFrame, bool]:
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    now = min(end * 86400, end * 86400 if now is None else now)
    end = min(end, (now - 1) // 86400 + 1) if now > 0 else 0
    files = auth_files(root, start, end)
    if not files:
        return pd.DataFrame(), False
    edge = root / "curated" / "edge.parquet"
    predicate = "a.src_user = ?" if entity_type == "user" else "(a.src_comp = ? OR a.dst_comp = ?)"
    args = [str(edge), now, files, start, end, now, entity_id] + ([entity_id] if entity_type == "host" else []) + [limit + 1]
    with duckdb.connect() as con:
        result = con.execute(f"""
            WITH first_seen AS (
                SELECT src_user, dst_comp, min(first_time) AS first_time
                FROM read_parquet(?) WHERE NOT is_local AND first_time <= ? GROUP BY src_user, dst_comp
            )
            SELECT a.time AS time_seconds, a.src_user AS user_id, a.auth_type,
                   a.src_comp AS source_host, a.dst_comp AS dest_host,
                   a.src_comp = a.dst_comp AS is_local,
                   CASE WHEN a.src_comp = a.dst_comp OR f.first_time IS NULL THEN NULL
                        ELSE a.time = f.first_time END AS first_observed
            FROM read_parquet(?, hive_partitioning=true) a
            LEFT JOIN first_seen f ON a.src_user = f.src_user AND a.dst_comp = f.dst_comp
            WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS} AND a.day BETWEEN ? AND ? AND a.time <= ? AND {predicate}
            ORDER BY a.time DESC, a.src_user DESC, a.src_comp DESC, a.dst_comp DESC LIMIT ?
        """, args).df()
    return result.iloc[:limit].sort_values(
        ["time_seconds", "user_id", "source_host", "dest_host"], kind="stable"
    ).reset_index(drop=True), len(result) > limit


def host_remote_context(root: Path, host: str, now: int) -> tuple[dict, pd.DataFrame, list[int]]:
    """Observed remote directions and outbound accounts through now, independent of the timeline's start day.

    Familiar sources use only complete days before the clock's current day. Missing days are returned so
    callers can avoid presenting an incomplete historical mode as known.
    """
    end_day = (now - 1) // 86400 + 1 if now > 0 else 0
    available = set(available_days(root))
    missing = sorted(set(range(1, end_day + 1)) - available)
    files = auth_files(root, 1, end_day)
    empty = {"incoming": 0, "source_hosts": 0, "outgoing": 0, "destination_hosts": 0, "outbound_ntlm": 0}
    columns = ["user_id", "first_outbound", "outbound_logons", "familiar_source", "prior_source_logons"]
    if not files:
        return empty, pd.DataFrame(columns=columns), missing

    with duckdb.connect() as con:
        counts = con.execute(f"""
            WITH selected AS (SELECT ? AS host),
            remote AS (
                SELECT a.src_comp, a.dst_comp, a.auth_type, s.host
                FROM read_parquet(?, hive_partitioning=true) a CROSS JOIN selected s
                WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS}
                  AND a.time <= ? AND a.src_comp <> a.dst_comp
                  AND (a.src_comp = s.host OR a.dst_comp = s.host)
            )
            SELECT count(*) FILTER (WHERE dst_comp = host) AS incoming,
                   count(DISTINCT src_comp) FILTER (WHERE dst_comp = host) AS source_hosts,
                   count(*) FILTER (WHERE src_comp = host) AS outgoing,
                   count(DISTINCT dst_comp) FILTER (WHERE src_comp = host) AS destination_hosts,
                   count(*) FILTER (WHERE src_comp = host AND auth_type = 'NTLM') AS outbound_ntlm
            FROM remote
        """, [host, files, now]).fetchone()
        summary = dict(zip(empty, (int(value) for value in counts)))
        accounts = con.execute(f"""
            SELECT a.src_user AS user_id, min(a.time) AS first_outbound,
                   count(*) AS outbound_logons
            FROM read_parquet(?, hive_partitioning=true) a
            WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS}
              AND a.time <= ? AND a.src_comp = ? AND a.src_comp <> a.dst_comp
            GROUP BY a.src_user ORDER BY first_outbound, user_id
        """, [files, now, host]).df()
        if accounts.empty:
            return summary, pd.DataFrame(columns=columns), missing

        accounts["familiar_source"] = "No earlier remote logons"
        accounts["prior_source_logons"] = pd.NA
        prior_day = end_day - 1
        missing_prior = any(day < end_day for day in missing)
        if prior_day < 1:
            accounts["familiar_source"] = "No earlier days"
        elif missing_prior:
            accounts["familiar_source"] = "Unknown: missing prior days"
        else:
            prior_files = auth_files(root, 1, prior_day)
            con.register("outbound_accounts", accounts[["user_id"]])
            familiar = con.execute(f"""
                WITH sources AS (
                    SELECT a.src_user AS user_id, a.src_comp AS source_host, count(*) AS n
                    FROM read_parquet(?, hive_partitioning=true) a
                    JOIN outbound_accounts u ON a.src_user = u.user_id
                    WHERE a.auth_orient = 'LogOn' AND {HUMAN_SUCCESS}
                      AND a.day < ? AND a.time <= ? AND a.src_comp <> a.dst_comp
                    GROUP BY a.src_user, a.src_comp
                ), ranked AS (
                    SELECT *, rank() OVER (PARTITION BY user_id ORDER BY n DESC) AS place,
                           count(*) OVER (PARTITION BY user_id) AS n_source_hosts
                    FROM sources
                )
                SELECT user_id, string_agg(source_host, ', ' ORDER BY source_host) AS familiar_source,
                       max(n) AS prior_source_logons, max(n_source_hosts) AS n_source_hosts
                FROM ranked WHERE place = 1 GROUP BY user_id
            """, [prior_files, end_day, now]).df()
            if not familiar.empty:
                only_here = familiar["familiar_source"].eq(host) & familiar["n_source_hosts"].eq(1)
                familiar.loc[only_here, "familiar_source"] = host + " (only observed source)"
                familiar = familiar.drop(columns="n_source_hosts")
                accounts = accounts.drop(columns=["familiar_source", "prior_source_logons"]).merge(
                    familiar, on="user_id", how="left"
                )
                accounts["familiar_source"] = accounts["familiar_source"].fillna("No earlier remote logons")
        return summary, accounts[columns], missing
