"""Small, clock-bounded summaries for supervisors. Missing inputs remain unknown."""
from pathlib import Path

import pandas as pd

from dashboard import clock, tv2_data
from dashboard.lanl_data import available_days, data_root
from dashboard.quality_data import QUALITY_DIR, TABLES


def completed_network(data, now, hours=24):
    """An hourly total becomes visible only at the end of its hour."""
    end = (data.hour_bin + 1) * clock.HOUR
    return data.loc[(end <= now) & (end > now - hours * clock.HOUR)].copy()


def visible_alerts(data, now, hours=24):
    if data.empty:
        return data.copy()
    return data.loc[(data.raised_at <= now) & (data.raised_at > now - hours * clock.HOUR)].copy()


def completed_coverage(data, now):
    return data.loc[data.day * clock.DAY <= now].copy()


def coverage_at(data, day):
    """All four sources stay explicit, including absent report rows."""
    return (data.loc[data.day == day].set_index("source").coverage
            .reindex(["auth", "flows", "dns", "proc"]).fillna("unknown"))


def prerequisites():
    """File presence is discoverability, never a claim of completeness or health."""
    from dashboard.views.alert_queue import _resolve_tv4_dir
    from dashboard.spread_data import data_root as spread_root, remote_logon_path
    from dashboard.process_data import tv6_root
    from dashboard.group_data import missing_inputs

    root, tv2, tv4 = data_root(), tv2_data.directory(), _resolve_tv4_dir()
    edge = (root / "curated/edge.parquet").is_file()
    auth = bool(available_days(root))
    spread = spread_root()
    queues = ["alerts_user_day", "alerts_user_hour", "alerts_host_day", "alerts_host_hour"]
    return {
        "V1": all((tv2 / f).is_file() for f in ("network_hourly.parquet", "network_metadata.json")),
        "V2": auth and edge,
        "V3": tv4 is not None and all((tv4 / f"{f}.parquet").is_file() for f in queues),
        "V4": auth and edge,
        "V5": spread is not None and remote_logon_path(spread).is_file(),
        "V6": not missing_inputs(Path(tv6_root()), spread),
        "V7": tv4 is not None and (tv4 / "eval_q6_curves.parquet").is_file(),
        "V8": all((QUALITY_DIR / f"{f}.csv").is_file() for f in TABLES),
        "V9": all((tv2 / f).is_file() for f in ("scaling_results.parquet", "scaling_metadata.json")),
    }


def read_table(path):
    """Return a separate status so absent, empty, and unreadable stay distinguishable."""
    path = Path(path)
    if not path.is_file():
        return None, "Input unavailable"
    try:
        data = pd.read_csv(path) if path.suffix == ".csv" else pd.read_parquet(path)
        return data, "Loaded" if not data.empty else "Input is empty"
    except Exception as exc:
        return None, f"Could not read {path.name}: {type(exc).__name__}"
