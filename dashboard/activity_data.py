"""Synthetic inputs and aggregation for the provisional V2 data contract."""

import duckdb
import pandas as pd


def synthetic_inputs() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Invent cleaned successful LogOn events and source-hour coverage."""
    events = pd.DataFrame(
        [
            (1, "U_SYN_01", "C_SYN_01"),
            (3601, "U_SYN_01", "C_SYN_02"),
            (3602, "U_SYN_01", "C_SYN_02"),
            (8 * 3600 + 1, "U_SYN_02", "C_SYN_01"),
            (86400 + 3601, "U_SYN_02", "C_SYN_02"),
            (86400 + 8 * 3600 + 1, "U_SYN_01", "C_SYN_01"),
            (86400 + 8 * 3600 + 2, "U_SYN_02", "C_SYN_01"),
        ],
        columns=["time_seconds", "user_id", "dest_host"],
    )
    coverage = pd.DataFrame(
        [(day, hour, not (day == 2 and hour == 5))
         for day in (1, 2) for hour in range(24)],
        columns=["day", "hour", "covered"],
    )
    return events, coverage


def aggregate_activity(
    events: pd.DataFrame, coverage: pd.DataFrame, entity_column: str,
    entities: list[str], start_day: int, end_day: int,
) -> pd.DataFrame:
    """Aggregate selected entities by relative hour; unknown coverage stays null.

    Counts cover the entire selected day range. If any day for an hour has
    unknown or false coverage, the aggregate for that hour is unknown.
    """
    if entity_column not in ("user_id", "dest_host"):
        raise ValueError("Unsupported entity column")
    if not entities:
        return pd.DataFrame(columns=["entity", "hour", "login_count"])
    selected = pd.DataFrame({"entity": entities})
    with duckdb.connect() as con:
        con.register("events", events)
        con.register("coverage", coverage)
        con.register("selected", selected)
        return con.execute(f"""
            WITH hours AS (SELECT range AS hour FROM range(24)),
            days AS (SELECT range AS day FROM range(?, ? + 1)),
            coverage_by_hour AS (
                SELECT h.hour, bool_and(coalesce(c.covered, false)) AS complete
                FROM hours h CROSS JOIN days d
                LEFT JOIN coverage c ON c.day = d.day AND c.hour = h.hour
                GROUP BY h.hour
            ),
            counts AS (
                SELECT {entity_column} AS entity,
                       ((time_seconds - 1) // 3600) % 24 AS hour,
                       count(*) AS n
                FROM events
                WHERE time_seconds >= (? - 1) * 86400 + 1
                  AND time_seconds < ? * 86400 + 1
                GROUP BY 1, 2
            )
            SELECT s.entity, h.hour,
                   CASE WHEN c.complete THEN coalesce(n.n, 0) ELSE NULL END AS login_count
            FROM selected s CROSS JOIN hours h
            JOIN coverage_by_hour c ON c.hour = h.hour
            LEFT JOIN counts n ON n.entity = s.entity AND n.hour = h.hour
            ORDER BY s.entity, h.hour
        """, [start_day, end_day, start_day, end_day]).df()
