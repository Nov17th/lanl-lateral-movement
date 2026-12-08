"""Synthetic curated authentication events for the V4 prototype."""

import pandas as pd


def synthetic_profile_events() -> pd.DataFrame:
    """Return invented successful logons, deliberately out of order."""
    return pd.DataFrame([
        (86401, "U_SYN_01", "C_SYN_02", "C_SYN_03"),
        (1, "U_SYN_01", "C_SYN_01", "C_SYN_02"),
        (3601, "U_SYN_02", "C_SYN_01", "C_SYN_02"),
        (7201, "U_SYN_01", "C_SYN_01", "C_SYN_02"),
        (90001, "U_SYN_02", "C_SYN_03", "C_SYN_02"),
        (172801, "U_SYN_01", "C_SYN_03", "C_SYN_02"),
    ], columns=["time_seconds", "user_id", "source_host", "dest_host"])


def profile_events(events: pd.DataFrame, entity_type: str, entity_id: str,
                   start_day: int, end_day: int) -> pd.DataFrame:
    """Mark first observed user/destination pairs before filtering the time window.

    Equal timestamps for a pair are all first-observed: ordering within a second
    is unknown. Host profiles include both incoming and outgoing logons.
    """
    if entity_type not in ("user", "host"):
        raise ValueError("Unsupported entity type")
    if start_day < 1 or end_day < start_day:
        raise ValueError("Invalid relative day range")
    result = events.copy()
    first_seen = result.groupby(["user_id", "dest_host"])["time_seconds"].transform("min")
    result["first_observed"] = result["time_seconds"].eq(first_seen)
    if entity_type == "user":
        matches = result["user_id"].eq(entity_id)
    else:
        matches = result["source_host"].eq(entity_id) | result["dest_host"].eq(entity_id)
    within_days = result["time_seconds"].between((start_day - 1) * 86400 + 1, end_day * 86400)
    result = result.loc[matches & within_days].copy()
    result["relative_day"] = (result["time_seconds"] - 1) // 86400 + 1
    result["hour_in_day"] = ((result["time_seconds"] - 1) % 86400) / 3600
    return result.sort_values(["time_seconds", "user_id", "source_host", "dest_host"], kind="stable").reset_index(drop=True)
