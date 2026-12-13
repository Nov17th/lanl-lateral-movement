"""Process activity on one host for the V4 process tab. No Streamlit in this module.

Reads from a data root (environment variable LANL_DATA):
  <root>/clean/proc/day=N/data_0.parquet          one row per process Start
  <root>/curated/tv6/proc_new_flags.parquet       first seen, host age, 24 h spread per (host, process)
  <root>/curated/tv6/proc_rarity.parquet          hosts that ever ran each process
  <root>/curated/tv6/logon_proc/day=N/...         logons with what started after them
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

WINDOW_S = 600              # seconds after a logon (pipeline/run_logon_proc.py --window)
WARMUP_DAYS = 3             # per-host warm-up (pipeline/run_logon_proc.py --warmup-days)
SPREAD_K = 100              # display default for "widespread": new on this many hosts in 24 h
SPREAD_COLUMNS = {10: "n_new_lt10_10m", 50: "n_new_lt50_10m", 100: "n_new_lt100_10m", 500: "n_new_lt500_10m"}

CATEGORY_LABELS = {
    "local": "New here, not widespread",
    "widespread": "New here, but widespread (likely rollout)",
    "warmup": "New here during host warm-up",
}

REQUIRED = {
    "proc_clean": Path("clean/proc"),
    "proc_new_flags": Path("curated/tv6/proc_new_flags.parquet"),
    "proc_rarity": Path("curated/tv6/proc_rarity.parquet"),
    "logon_proc": Path("curated/tv6/logon_proc"),
}


def data_root_from_env(var: str = "LANL_DATA") -> Path | None:
    value = os.environ.get(var)
    return Path(value) if value else None


def missing_inputs(root: Path) -> list[str]:
    return [str(rel) for rel in REQUIRED.values() if not (root / rel).exists()]


def relative_clock(seconds: pd.Series) -> pd.DataFrame:
    """LANL relative seconds -> relative day and hh:mm:ss within that day (not wall-clock time)."""
    s = seconds.astype("int64")
    day = (s - 1) // 86400 + 1
    sec = (s - 1) % 86400
    clock = (sec // 3600).map("{:02d}".format) + ":" + (sec % 3600 // 60).map("{:02d}".format) \
        + ":" + (sec % 60).map("{:02d}".format)
    return pd.DataFrame({"day": day, "clock": clock})


@dataclass
class HostActivity:
    host: str
    start_day: int
    end_day: int
    days_with_proc: list[int]   # selected days on which the host has at least one Start
    n_starts: int               # all process Starts in the period
    n_procs: int                # distinct processes started in the period
    n_logons_in: int            # remote human logons into the host in the period
    new_starts: pd.DataFrame    # first-ever Starts of a process on this host, with category and preceding logon
    logons_new: pd.DataFrame    # logons followed within WINDOW_S by a process new to this host


class ProcessStore:
    """Read-only access to the proc tables. One DuckDB connection; each call uses its own cursor."""

    def __init__(self, root: Path):
        self.root = Path(root)
        missing = missing_inputs(self.root)
        if missing:
            raise FileNotFoundError(f"missing under {self.root}: {', '.join(missing)}")
        self.con = duckdb.connect()
        for name, rel in REQUIRED.items():
            path = self.root / rel
            if path.is_dir():
                src = f"read_parquet('{_sql_path(path / 'day=*' / 'data_0.parquet')}', hive_partitioning=true)"
            else:
                src = f"read_parquet('{_sql_path(path)}')"
            self.con.execute(f"CREATE VIEW {name} AS SELECT * FROM {src}")

    def _cur(self):
        return self.con.cursor()

    def hosts(self) -> list[str]:
        rows = self._cur().execute(
            "SELECT DISTINCT comp FROM proc_new_flags ORDER BY length(comp), comp").fetchall()
        return [r[0] for r in rows]

    def day_range(self) -> tuple[int, int]:
        lo, hi = self._cur().execute("SELECT min(day), max(day) FROM proc_clean").fetchall()[0]
        return int(lo), int(hi)

    def host_activity(self, host: str, start_day: int, end_day: int, window_s: int = WINDOW_S,
                      warmup_days: int = WARMUP_DAYS, spread_k: int = SPREAD_K) -> HostActivity:
        if start_day < 1 or end_day < start_day:
            raise ValueError("invalid relative day range")
        if spread_k not in SPREAD_COLUMNS:
            raise ValueError(f"spread_k must be one of {sorted(SPREAD_COLUMNS)} (columns stored in logon_proc)")
        cur = self._cur()
        per_day = cur.execute(
            "SELECT day, count(*) FROM proc_clean WHERE comp = ? AND day BETWEEN ? AND ? GROUP BY day ORDER BY day",
            [host, start_day, end_day]).fetchall()
        n_procs = cur.execute(
            "SELECT count(DISTINCT proc) FROM proc_clean WHERE comp = ? AND day BETWEEN ? AND ?",
            [host, start_day, end_day]).fetchall()[0][0]
        n_logons_in = cur.execute(
            "SELECT count(*) FROM logon_proc WHERE dst_comp = ? AND day BETWEEN ? AND ?",
            [host, start_day, end_day]).fetchall()[0][0]

        # first-ever Starts of a process on this host; several accounts in the same second are merged
        new = cur.execute(f"""
            WITH s AS (
                SELECT p.time, p.proc,
                       string_agg(DISTINCT p."user", ', ' ORDER BY p."user") AS accounts,
                       any_value(f.host_age_days) AS host_age_days,
                       any_value(f.n_hosts_new_24h) AS n_hosts_new_24h
                FROM proc_clean p
                JOIN proc_new_flags f ON f.comp = p.comp AND f.proc = p.proc AND f.first_time = p.time
                WHERE p.comp = ? AND p.day BETWEEN ? AND ?
                GROUP BY p.time, p.proc),
            l_raw AS (
                SELECT time, src_user, src_comp FROM logon_proc WHERE dst_comp = ? AND day BETWEEN ? AND ?),
            l AS (
                SELECT time, string_agg(DISTINCT src_user, ', ' ORDER BY src_user) AS logon_users,
                       string_agg(DISTINCT src_comp, ', ' ORDER BY src_comp) AS logon_sources
                FROM l_raw GROUP BY time),
            last_logon AS (
                SELECT s.time, s.proc, l.time AS logon_time, l.logon_users, l.logon_sources
                FROM s ASOF LEFT JOIN l ON s.time >= l.time),
            n_before AS (
                SELECT s.time, s.proc, count(l_raw.time) AS n_logons_before
                FROM s LEFT JOIN l_raw ON l_raw.time BETWEEN s.time - {int(window_s)} AND s.time
                GROUP BY s.time, s.proc)
            SELECT s.time, s.proc, s.accounts, s.host_age_days, s.n_hosts_new_24h,
                   r.n_hosts AS hosts_ever,
                   CASE WHEN s.host_age_days < {int(warmup_days)} THEN 'warmup'
                        WHEN s.n_hosts_new_24h >= {int(spread_k)} THEN 'widespread'
                        ELSE 'local' END AS category,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_time END AS logon_time,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_users END AS logon_users,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_sources END AS logon_sources,
                   nb.n_logons_before
            FROM s
            JOIN proc_rarity r ON r.proc = s.proc
            JOIN last_logon ll ON ll.time = s.time AND ll.proc = s.proc
            JOIN n_before nb ON nb.time = s.time AND nb.proc = s.proc
            ORDER BY s.time, s.proc""",
            [host, start_day, end_day, host, start_day - 1, end_day]).df()
        new["secs_after_logon"] = (new["time"] - new["logon_time"]).astype("Int64")
        new = pd.concat([new, relative_clock(new["time"])], axis=1) if len(new) else \
            new.assign(day=pd.Series(dtype="int64"), clock=pd.Series(dtype="object"))

        col = SPREAD_COLUMNS[spread_k]
        logons = cur.execute(f"""
            SELECT time, src_user, src_comp, n_new_mature_10m, {col} AS n_new_local_10m
            FROM logon_proc
            WHERE dst_comp = ? AND day BETWEEN ? AND ? AND n_new_mature_10m > 0
            ORDER BY time, src_user, src_comp""", [host, start_day, end_day]).df()
        logons = pd.concat([logons, relative_clock(logons["time"])], axis=1) if len(logons) else \
            logons.assign(day=pd.Series(dtype="int64"), clock=pd.Series(dtype="object"))

        return HostActivity(
            host=host, start_day=start_day, end_day=end_day,
            days_with_proc=[int(d) for d, _ in per_day],
            n_starts=int(sum(n for _, n in per_day)), n_procs=int(n_procs), n_logons_in=int(n_logons_in),
            new_starts=new, logons_new=logons)

    def user_destinations(self, user: str, time_seconds: int) -> pd.DataFrame:
        """Hosts the account logged on to remotely in the relative hour holding time_seconds, most
        logons followed by a new process first (V3 user alerts carry an account, not a host)."""
        hour_lo = (int(time_seconds) - 1) // 3600 * 3600 + 1
        day = (hour_lo - 1) // 86400 + 1
        return self._cur().execute("""
            SELECT dst_comp, count(*) AS n_logons,
                   sum(CASE WHEN n_new_mature_10m > 0 THEN 1 ELSE 0 END) AS n_logons_new,
                   min(time) AS first_time
            FROM logon_proc
            WHERE day = ? AND src_user = ? AND time BETWEEN ? AND ?
            GROUP BY dst_comp
            ORDER BY n_logons_new DESC, n_logons DESC, length(dst_comp), dst_comp""",
            [day, user, hour_lo, hour_lo + 3599]).df()


def resolve_context(store: ProcessStore, entity_type: str, entity_id: str, time_seconds: int):
    """V3 hand-off (InvestigationContext fields) -> (host or None, host options, relative day).

    A host alert opens that host. A user alert opens the host the account reached in that hour with the
    most logons followed by a new process; the other hosts it reached that hour are the options."""
    day = (int(time_seconds) - 1) // 86400 + 1
    if entity_type == "host":
        return entity_id, [entity_id], day
    if entity_type == "user":
        hosts = store.user_destinations(entity_id, time_seconds)["dst_comp"].tolist()
        return (hosts[0] if hosts else None), hosts, day
    raise ValueError("entity_type must be 'user' or 'host'")


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")
