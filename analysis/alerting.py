"""Causal alert threshold and first-alert hour, shared by b6 evaluation and the V3 queue.

The analyst sets a budget B (alerts per day) in advance. On day d the threshold X_d
is the (B * n)-th highest daily-max score over the n reference days [d-7, d-1],
warm-up days left out, and never below MIN_SCORE. Only past days are used, so X_d
is fixed at 00:00 of day d and there is no ranking within the day.

An entity raises an alert at the END of the first hour h of day d whose score is
>= X_d: that is the first moment every logon of the hour is known.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from analysis.feature_spec import DAY_SECONDS, HOUR_SECONDS, WARMUP_DAYS

REF_DAYS = 7  # same window as the scoring baseline
# Below this score an hour has nothing unusual beyond the peer floor; the hour tables
# keep only hours at or above it, so a threshold may never drop under it.
MIN_SCORE = 1.0


def reference_days(d: int) -> list[int]:
    """Past days used for X_d: [d-7, d-1] without warm-up days, else day d-1 alone (day 4)."""
    days = [x for x in range(max(1, d - REF_DAYS), d) if x > WARMUP_DAYS]
    return days or ([d - 1] if d > 1 else [])


def causal_thresholds(
    day_scores: pd.DataFrame, score_col: str, budgets: Sequence[float], min_score: float = MIN_SCORE
) -> pd.DataFrame:
    """X_d per day (index) and budget (columns) from one row per entity-day holding its daily max.

    Day 1 has no past day, so its threshold is +inf (no alert). min_score is the floor: keep MIN_SCORE for the
    z-score, whose hour tables stop there; a score whose hour table keeps every hour can pass its own lower floor.
    """
    by_day = {int(d): g[score_col].to_numpy(dtype=np.float64) for d, g in day_scores.groupby("day")}
    b = np.asarray(budgets, dtype=np.float64)
    rows = {}
    for d in sorted(by_day):
        ref_days = [x for x in reference_days(d) if x in by_day]
        if not ref_days:
            rows[d] = np.full(len(b), np.inf)
            continue
        ref = np.sort(np.concatenate([by_day[x] for x in ref_days]))[::-1]
        k = np.clip(np.ceil(b * len(ref_days)).astype(int), 1, len(ref)) - 1
        rows[d] = np.maximum(ref[k], min_score)
    return pd.DataFrame.from_dict(rows, orient="index", columns=list(budgets))


def first_alert_hour(hours: pd.DataFrame, key: str, score_col: str, x_by_day: pd.Series) -> pd.DataFrame:
    """Earliest hour_of_day per (key, day) whose score >= X_d. Columns: key, day, alert_hour."""
    hit = hours.loc[hours[score_col].to_numpy() >= hours["day"].map(x_by_day).to_numpy(), [key, "day", "hour_of_day"]]
    return hit.groupby([key, "day"], as_index=False)["hour_of_day"].min().rename(columns={"hour_of_day": "alert_hour"})


def hour_first_second(day, hour):
    """First LANL second of hour `hour` on day `day` (InvestigationContext.time_seconds)."""
    return (day - 1) * DAY_SECONDS + hour * HOUR_SECONDS + 1


def hour_end_second(day, hour):
    """Last LANL second of the hour: when the hour's alert is raised."""
    return (day - 1) * DAY_SECONDS + (hour + 1) * HOUR_SECONDS
