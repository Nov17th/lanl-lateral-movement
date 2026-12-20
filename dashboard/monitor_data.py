"""Causal display helpers for the master monitor; no ground-truth labels."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from analysis.alerting import causal_thresholds, first_alert_hour, hour_end_second, hour_first_second


def host_queue(days, hours, budget):
    """First threshold-crossing hour per target host and day, using prior-day thresholds."""
    required_day = {"dst_comp", "day", "score_host_q3"}
    required_hour = required_day | {"hour_of_day"}
    if not required_day.issubset(days.columns) or not required_hour.issubset(hours.columns):
        raise ValueError("Target-host alert exports lack the required hour or score columns")
    if days.empty or hours.empty:
        return hours.iloc[0:0].copy()
    thresholds = causal_thresholds(days[["day", "score_host_q3"]], "score_host_q3", [budget])[budget]
    first = first_alert_hour(hours, "dst_comp", "score_host_q3", thresholds)
    queue = first.rename(columns={"alert_hour": "hour_of_day"}).merge(
        hours, on=["dst_comp", "day", "hour_of_day"], how="left"
    )
    queue["threshold"] = queue["day"].map(thresholds)
    queue["raised_at"] = hour_end_second(queue["day"], queue["hour_of_day"])
    queue["time_seconds"] = hour_first_second(queue["day"], queue["hour_of_day"])
    return queue


def ranked_alerts(frame, kind, multiple=2.0, newest_first=False):
    """Rank within one queue, using only the score at its first crossing hour."""
    if frame is None or frame.empty:
        return frame
    result = frame.copy()
    identity, score = ("user_id", "score_full") if kind == "user" else ("dst_comp", "score_host_q3")
    result["entity"] = result[identity].astype(str)
    result["alert_score"] = pd.to_numeric(result[score], errors="coerce")
    threshold = pd.to_numeric(result["threshold"], errors="coerce")
    result["threshold_multiple"] = (result.alert_score / threshold.where(threshold > 0)).replace(
        [np.inf, -np.inf], np.nan)
    result["priority"] = result.threshold_multiple.ge(multiple)
    order = ["raised_at", "priority", "entity"] if newest_first else ["priority", "raised_at", "entity"]
    return result.sort_values(order, ascending=[False, False, True]).reset_index(drop=True)


@dataclass(frozen=True)
class NotificationCursor:
    now: int
    signature: tuple
    enabled: bool


def notification_batch(queues, now, signature, previous, enabled=True):
    """Notify once on forward replay, silently baseline loads, rewinds and settings.

    Only arrivals still in the displayed observation window are announced. A
    constant-size cursor avoids retaining an unbounded per-session event log.
    """
    cursor = NotificationCursor(int(now), signature, enabled)
    arrivals = []
    if (previous is not None and enabled and previous.enabled
            and signature == previous.signature and now > previous.now):
        for kind, frame in queues.items():
            if frame is None or frame.empty:
                continue
            rows = frame.loc[frame.priority & frame.raised_at.gt(previous.now) & frame.raised_at.le(now)]
            arrivals.extend({"kind": kind, **row} for row in rows.to_dict("records"))
    return cursor, sorted(arrivals, key=lambda row: (-row["raised_at"], row["entity"]))
