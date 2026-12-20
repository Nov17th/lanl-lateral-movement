"""Process activity on one host for the V4 process tab. No Streamlit in this module.

Every query stops at the dashboard's clock (`now`): a period runs from t_lo to t_hi <= now, a logon counts as
followed by a new process only once its 10-minute window has ended by now, and the number of hosts that ran a process
counts hosts up to now. Nothing after now is read.

With the closed-loop SOC replay (docs/soc-loop.md), pass its run: the logons its cut-offs blocked are left out, as
in V5 and V6 (in the replay's world they never happened), and cut_offs() lists the host's or account's cut-offs in
the period. Process Starts are kept: the replay removes logons only.

An account new here: a human account runs its first program on the host within WINDOW_S after its own remote logon
into the host (account_firsts). The first runs are read up to now (first_time <= now); the logon must be one the
replay kept.

Reads from the team's data folder, as V2 and V4 do (tv6_root: LANL_OUT, or data/ when unset; LANL_DATA overrides it):
  <root>/clean/proc/day=N/data_0.parquet          one row per process Start
  <root>/curated/tv6/proc_new_flags.parquet       first start, host age, 24 h spread per (host, process)
  <root>/curated/tv6/logon_proc/day=N/...         logons with what started after them
  <root>/curated/tv6/account_first_run.parquet    when each human account first started a process on each host
                                                  (pipeline/run_account_first_run.py); without it, no account signal
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from dashboard import soc_state as soc

DAY = 86400
# Parameters and where they come from. None was picked from the red team labels.
# A process within 10 min after a logon: question 8 of the team's alert review checklist (docs/review_checklist.md).
WINDOW_S = 600              # pipeline/run_logon_proc.py --window
# A host's first days of proc data are mostly "new" processes; from the data alone, before any label was read:
# 100% of a host's active (host, process) pairs are new on its first day, 19% on its second, 11% on its third, 6% on
# its fourth, within the 1-12% a day seen later (reports/tv6/clean_proc, warmup_by_host_age.csv).
WARMUP_DAYS = 3             # pipeline/run_logon_proc.py --warmup-days
# A fleet-wide rollout: a process that becomes new on >= 100 hosts. Set as a round number when cleaning proc, which
# reads no labels (reports/tv6/clean_proc K30). The labels were compared with 10/50/100/500 only later
# (reports/tv6/logon_proc) and did not change it. Only a display default: the attacker's own tools can spread too.
SPREAD_K = 100
# A host that takes more than this many remote logons in 10 min (one every 30 s) gets so many logons that a new
# process on it cannot be tied to one of them. Set from that reasoning, not from the labels. On the data it falls in a
# wide gap: the shared servers take hundreds per 10 min (C528: ~840), most hosts fewer than 5.
BUSY_LOGONS = 20
SPREAD_COLUMNS = {10: "n_new_lt10_10m", 50: "n_new_lt50_10m", 100: "n_new_lt100_10m", 500: "n_new_lt500_10m"}

CATEGORY_LABELS = {
    "local": "New here, not widespread",
    "widespread": "New here, but widespread (likely rollout)",
    "warmup": "New here during host warm-up",
}

# An account new here (account_firsts): its first program on the host, within WINDOW_S after its own logon into it.
# In the host's warm-up every account is new, so those are told apart, as warm-up processes are.
ACCOUNT_LABELS = {
    "account": "Account new here, right after its own logon",
    "warmup": "Account new here during host warm-up",
}

REQUIRED = {
    "proc_clean": Path("clean/proc"),
    "proc_new_flags": Path("curated/tv6/proc_new_flags.parquet"),
    "logon_proc": Path("curated/tv6/logon_proc"),
}
# Built after the others (pipeline/run_account_first_run.py); the tab works without it, with no account signal.
OPTIONAL = {
    "account_first_run": Path("curated/tv6/account_first_run.parquet"),
}
ACCOUNT_COLUMNS = ["time", "comp", "account", "procs", "logon_time", "logon_sources", "secs_after_logon",
                   "host_age_days", "category", "day", "clock"]


def tv6_root() -> Path:
    """The folder holding clean/proc and curated/tv6: the team's data folder, found as V2 and V4 find it
    (dashboard/lanl_data.py: LANL_OUT, or data/ when unset), so TV6's tables sit next to TV3's clean/ and curated/.
    LANL_DATA, when set, points to a separate copy of TV6's tables instead."""
    value = os.environ.get("LANL_DATA") or os.environ.get("LANL_OUT") or "data"
    return Path(value).expanduser().resolve()


def missing_inputs(root: Path) -> list[str]:
    return [str(rel) for rel in REQUIRED.values() if not (root / rel).exists()]


def day_of(seconds: int) -> int:
    """LANL relative second -> relative day (day 1 holds seconds 1..86400)."""
    return (int(seconds) - 1) // DAY + 1


def at(seconds: int) -> str:
    """LANL relative second -> 'day N hh:mm' (relative day and time, not a calendar date)."""
    s = int(seconds) - 1
    return f"day {s // DAY + 1} {s % DAY // 3600:02d}:{s % 3600 // 60:02d}"


def relative_clock(seconds: pd.Series) -> pd.DataFrame:
    """LANL relative seconds -> relative day and hh:mm:ss within that day (not wall-clock time)."""
    s = seconds.astype("int64")
    day = (s - 1) // DAY + 1
    sec = (s - 1) % DAY
    clock = (sec // 3600).map("{:02d}".format) + ":" + (sec % 3600 // 60).map("{:02d}".format) \
        + ":" + (sec % 60).map("{:02d}".format)
    return pd.DataFrame({"day": day, "clock": clock})


@dataclass
class HostActivity:
    host: str
    t_lo: int                   # first second of the period
    t_hi: int                   # last second of the period, never after now
    now: int                    # the dashboard's clock: everything up to this second is known
    days_with_proc: list[int]   # days of the period on which the host has at least one Start
    n_starts: int               # all process Starts in the period
    n_procs: int                # distinct processes started in the period
    n_logons_in: int            # remote human logons into the host in the period
    n_logons_done: int          # of those, logons whose 10-min window has ended by now
    new_starts: pd.DataFrame    # first-ever Starts of a process on this host, with category and preceding logon
    logons_new: pd.DataFrame    # logons followed within WINDOW_S by a process new to this host (window ended by now)
    n_logons_blocked: int = 0   # remote logons into the host in the period that the SOC replay's cut-offs blocked:
                                # left out of every count and table above
    # accounts new here (ProcessStore.account_firsts); None when account_first_run.parquet is not built
    account_firsts: pd.DataFrame | None = field(default_factory=lambda: pd.DataFrame(columns=ACCOUNT_COLUMNS))

    @property
    def start_day(self) -> int:
        return day_of(self.t_lo)

    @property
    def end_day(self) -> int:
        return day_of(self.t_hi)


class ProcessStore:
    """Read-only access to the proc tables. One DuckDB connection; each call uses its own cursor."""

    def __init__(self, root: Path):
        self.root = Path(root)
        missing = missing_inputs(self.root)
        if missing:
            raise FileNotFoundError(f"missing under {self.root}: {', '.join(missing)}")
        self.con = duckdb.connect()
        present = {k: v for k, v in OPTIONAL.items() if (self.root / v).exists()}
        self.has_account_firsts = "account_first_run" in present
        for name, rel in {**REQUIRED, **present}.items():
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

    def host_activity(self, host: str, t_lo: int, t_hi: int, now: int | None = None, window_s: int = WINDOW_S,
                      warmup_days: int = WARMUP_DAYS, spread_k: int = SPREAD_K,
                      run: soc.SocRun | None = None) -> HostActivity:
        """What the host started from t_lo to t_hi (LANL seconds, both included), as known at now (default t_hi).
        run: the SOC replay's run; the logons its cut-offs blocked are left out."""
        t_lo, t_hi = int(t_lo), int(t_hi)
        now = t_hi if now is None else int(now)
        if t_lo < 1 or t_hi < t_lo:
            raise ValueError("invalid period")
        if t_hi > now:
            raise ValueError("the period ends after now: nothing after the clock is known")
        if spread_k not in SPREAD_COLUMNS:
            raise ValueError(f"spread_k must be one of {sorted(SPREAD_COLUMNS)} (columns stored in logon_proc)")
        d_lo, d_hi = day_of(t_lo), day_of(t_hi)
        period = [host, d_lo, d_hi, t_lo, t_hi]
        in_period = "comp = ? AND day BETWEEN ? AND ? AND time BETWEEN ? AND ?"
        cur = self._cur()
        kept = _kept(cur, run, "lp", d_lo - 1, d_hi)   # l_raw below reaches back to the day before
        per_day = cur.execute(
            f"SELECT day, count(*) FROM proc_clean WHERE {in_period} GROUP BY day ORDER BY day", period).fetchall()
        n_procs = cur.execute(f"SELECT count(DISTINCT proc) FROM proc_clean WHERE {in_period}", period).fetchall()[0][0]
        n_logons_in, n_logons_done, n_logons_blocked = cur.execute(
            f"SELECT count(*) FILTER (WHERE kept), count(*) FILTER (WHERE kept AND time + {int(window_s)} <= {now}), "
            f"count(*) FILTER (WHERE NOT kept) FROM (SELECT time, {kept} AS kept FROM logon_proc lp "
            f"WHERE {in_period.replace('comp', 'dst_comp', 1)})", period).fetchall()[0]

        # first-ever Starts of a process on this host; several accounts in the same second are merged.
        # hosts_by_now: hosts that had started the process by now (proc_new_flags holds each host's first start).
        new = cur.execute(f"""
            WITH s AS (
                SELECT p.time, p.proc,
                       string_agg(DISTINCT p."user", ', ' ORDER BY p."user") AS accounts,
                       any_value(f.host_age_days) AS host_age_days,
                       any_value(f.n_hosts_new_24h) AS n_hosts_new_24h
                FROM proc_clean p
                JOIN proc_new_flags f ON f.comp = p.comp AND f.proc = p.proc AND f.first_time = p.time
                WHERE p.comp = ? AND p.day BETWEEN ? AND ? AND p.time BETWEEN ? AND ?
                GROUP BY p.time, p.proc),
            r AS (
                SELECT proc, count(*) AS hosts_by_now FROM proc_new_flags
                WHERE first_time <= {now} AND proc IN (SELECT proc FROM s) GROUP BY proc),
            l_raw AS (
                SELECT time, src_user, src_comp FROM logon_proc lp
                WHERE dst_comp = ? AND day BETWEEN ? AND ? AND time <= ? AND {kept}),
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
                   r.hosts_by_now,
                   CASE WHEN s.host_age_days < {int(warmup_days)} THEN 'warmup'
                        WHEN s.n_hosts_new_24h >= {int(spread_k)} THEN 'widespread'
                        ELSE 'local' END AS category,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_time END AS logon_time,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_users END AS logon_users,
                   CASE WHEN s.time - ll.logon_time <= {int(window_s)} THEN ll.logon_sources END AS logon_sources,
                   nb.n_logons_before
            FROM s
            JOIN r ON r.proc = s.proc
            JOIN last_logon ll ON ll.time = s.time AND ll.proc = s.proc
            JOIN n_before nb ON nb.time = s.time AND nb.proc = s.proc
            ORDER BY s.time, s.proc""",
            [*period, host, d_lo - 1, d_hi, t_hi]).df()
        new["secs_after_logon"] = (new["time"] - new["logon_time"]).astype("Int64")
        new = pd.concat([new, relative_clock(new["time"])], axis=1) if len(new) else \
            new.assign(day=pd.Series(dtype="int64"), clock=pd.Series(dtype="object"))

        col = SPREAD_COLUMNS[spread_k]
        logons = cur.execute(f"""
            SELECT time, src_user, src_comp, n_new_mature_10m, {col} AS n_new_local_10m
            FROM logon_proc lp
            WHERE dst_comp = ? AND day BETWEEN ? AND ? AND time BETWEEN ? AND ?
              AND time + {int(window_s)} <= {now} AND n_new_mature_10m > 0 AND {kept}
            ORDER BY time, src_user, src_comp""", period).df()
        logons = pd.concat([logons, relative_clock(logons["time"])], axis=1) if len(logons) else \
            logons.assign(day=pd.Series(dtype="int64"), clock=pd.Series(dtype="object"))

        firsts = self._account_firsts(cur, kept, t_lo, t_hi, "comp", host, window_s, warmup_days) \
            if self.has_account_firsts else None

        return HostActivity(
            host=host, t_lo=t_lo, t_hi=t_hi, now=now,
            days_with_proc=[int(d) for d, _ in per_day],
            n_starts=int(sum(n for _, n in per_day)), n_procs=int(n_procs),
            n_logons_in=int(n_logons_in), n_logons_done=int(n_logons_done),
            new_starts=new, logons_new=logons, n_logons_blocked=int(n_logons_blocked), account_firsts=firsts)

    def account_firsts(self, user: str, t_lo: int, t_hi: int, now: int | None = None, window_s: int = WINDOW_S,
                       warmup_days: int = WARMUP_DAYS, run: soc.SocRun | None = None) -> pd.DataFrame | None:
        """The hosts this account was new to from t_lo to t_hi (LANL seconds, both included), as known at now (default
        t_hi): its first program there started within window_s after its own remote logon into the host. Columns as
        HostActivity.account_firsts; None when account_first_run.parquet is not built. run: the SOC replay's run;
        a logon its cut-offs blocked does not count."""
        t_lo, t_hi = int(t_lo), int(t_hi)
        now = t_hi if now is None else int(now)
        if t_hi > now:
            raise ValueError("the period ends after now: nothing after the clock is known")
        if not self.has_account_firsts:
            return None
        cur = self._cur()
        kept = _kept(cur, run, "lp", day_of(max(1, t_lo - window_s)), day_of(t_hi))
        return self._account_firsts(cur, kept, t_lo, t_hi, '"user"', user, window_s, warmup_days)

    def _account_firsts(self, cur, kept: str, t_lo: int, t_hi: int, column: str, value: str, window_s: int,
                        warmup_days: int) -> pd.DataFrame:
        """First runs by a human account on a host in t_lo..t_hi (t_hi <= now: nothing later is read) for one host
        (column 'comp') or one account (column '"user"'), each with the account's last remote logon into the host in
        the window_s before it (kept: _kept's condition on alias lp; a first run with no such logon is left out),
        the programs it started at that second and the host's age in days of process data (warm-up: below
        warmup_days)."""
        d_lo, d_hi = day_of(max(1, t_lo - window_s)), day_of(t_hi)
        df = cur.execute(f"""
            WITH f AS (
                SELECT comp, "user", first_time FROM account_first_run
                WHERE {column} = ? AND first_time BETWEEN ? AND ?),
            lg AS (
                SELECT f.comp, f."user", f.first_time, lp.time, lp.src_comp
                FROM f JOIN logon_proc lp
                  ON lp.dst_comp = f.comp AND lp.src_user = f."user"
                 AND lp.time BETWEEN f.first_time - {int(window_s)} AND f.first_time
                WHERE lp.day BETWEEN {d_lo} AND {d_hi} AND {kept}),
            last AS (
                SELECT comp, "user", first_time, max(time) AS logon_time FROM lg GROUP BY ALL),
            src AS (
                SELECT l.comp, l."user", l.first_time, l.logon_time,
                       string_agg(DISTINCT lg.src_comp, ', ' ORDER BY lg.src_comp) AS logon_sources
                FROM last l JOIN lg ON lg.comp = l.comp AND lg."user" = l."user" AND lg.first_time = l.first_time
                                   AND lg.time = l.logon_time
                GROUP BY ALL),
            procs AS (
                SELECT p.comp, p."user", p.time, string_agg(DISTINCT p.proc, ', ' ORDER BY p.proc) AS procs
                FROM proc_clean p JOIN src s ON p.comp = s.comp AND p."user" = s."user" AND p.time = s.first_time
                WHERE p.day BETWEEN {day_of(t_lo)} AND {d_hi} AND p.{column} = ?
                GROUP BY ALL),
            age AS (
                SELECT comp, min(host_first_day) AS host_first_day FROM proc_new_flags
                WHERE comp IN (SELECT comp FROM src) GROUP BY comp)
            SELECT s.first_time AS time, s.comp, s."user" AS account, pr.procs, s.logon_time, s.logon_sources,
                   s.first_time - s.logon_time AS secs_after_logon,
                   (s.first_time - 1) // {DAY} + 1 - a.host_first_day AS host_age_days,
                   CASE WHEN (s.first_time - 1) // {DAY} + 1 - a.host_first_day < {int(warmup_days)} THEN 'warmup'
                        ELSE 'account' END AS category
            FROM src s
            JOIN age a ON a.comp = s.comp
            LEFT JOIN procs pr ON pr.comp = s.comp AND pr."user" = s."user" AND pr.time = s.first_time
            ORDER BY s.first_time, s."user", s.comp""", [value, t_lo, t_hi, value]).df()
        if df.empty:
            return pd.DataFrame(columns=ACCOUNT_COLUMNS)
        return pd.concat([df, relative_clock(df["time"])], axis=1)[ACCOUNT_COLUMNS]

    def user_destinations(self, user: str, t_lo: int, t_hi: int, now: int | None = None,
                          run: soc.SocRun | None = None) -> pd.DataFrame:
        """Hosts the account logged on to remotely from t_lo to t_hi (LANL seconds, both included), as known at now
        (default t_hi): most logons followed by a new process first, counting only logons whose 10-min window has
        ended by now; busy hosts last. A busy host (busy: True) took more than BUSY_LOGONS remote logons per 10 min on
        average in the period, from every account (logons_per_10min): a shared server, where a new process cannot be
        tied to one logon, so its count says little about this account. A user profile (V4) or a user alert (V3)
        names an account, not a host: these are its hosts. run: the SOC replay's run; the logons its cut-offs blocked
        are left out."""
        t_lo, t_hi = int(t_lo), int(t_hi)
        now = t_hi if now is None else int(now)
        if t_hi > now:
            raise ValueError("the period ends after now: nothing after the clock is known")
        cur = self._cur()
        kept = _kept(cur, run, "lp", day_of(t_lo), day_of(t_hi))
        windows = (t_hi - t_lo + 1) / WINDOW_S
        period = [day_of(t_lo), day_of(t_hi), t_lo, t_hi]
        return cur.execute(f"""
            WITH mine AS (
                SELECT dst_comp, count(*) AS n_logons,
                       count(*) FILTER (WHERE n_new_mature_10m > 0 AND time + {WINDOW_S} <= {now}) AS n_logons_new,
                       min(time) AS first_time
                FROM logon_proc lp
                WHERE day BETWEEN ? AND ? AND src_user = ? AND time BETWEEN ? AND ? AND {kept}
                GROUP BY dst_comp),
            every AS (
                SELECT dst_comp, count(*) AS n_logons_all
                FROM logon_proc lp
                WHERE day BETWEEN ? AND ? AND time BETWEEN ? AND ? AND {kept}
                  AND dst_comp IN (SELECT dst_comp FROM mine)
                GROUP BY dst_comp)
            SELECT m.dst_comp, m.n_logons, m.n_logons_new, m.first_time,
                   round(e.n_logons_all / {windows}, 1) AS logons_per_10min,
                   e.n_logons_all / {windows} > {BUSY_LOGONS} AS busy
            FROM mine m JOIN every e USING (dst_comp)
            ORDER BY busy, n_logons_new DESC, n_logons DESC, length(dst_comp), dst_comp""",
            [period[0], period[1], user, t_lo, t_hi, *period]).df()


def resolve_context(store: ProcessStore, entity_type: str, entity_id: str, time_seconds: int,
                    run: soc.SocRun | None = None):
    """V3 hand-off (InvestigationContext fields) -> (host or None, host options, relative day).

    A host alert opens that host. A user alert opens the host the account reached in that hour with the
    most logons followed by a new process, busy shared servers last (user_destinations); the other hosts it reached
    that hour are the options. run: the SOC replay's run; logons it blocked do not count."""
    day = day_of(time_seconds)
    if entity_type == "host":
        return entity_id, [entity_id], day
    if entity_type == "user":   # the alert's hour, as known when it ends and the alert is raised
        hour_lo = (int(time_seconds) - 1) // 3600 * 3600 + 1
        hosts = store.user_destinations(entity_id, hour_lo, hour_lo + 3599, run=run)["dst_comp"].tolist()
        return (hosts[0] if hosts else None), hosts, day
    raise ValueError("entity_type must be 'user' or 'host'")


def cut_offs(run: soc.SocRun | None, now: int, t_lo: int, t_hi: int, host: str | None = None,
             account: str | None = None) -> pd.DataFrame:
    """The SOC's cut-offs of this host (isolated) or account (reset) that held at some point from t_lo to t_hi, as
    known at now, oldest first: kind, target, start_at, end_at, state (soc_state.actions_as_of). Empty without the
    replay."""
    cols = ["kind", "target", "start_at", "end_at", "state"]
    if run is None:
        return pd.DataFrame(columns=cols)
    a = soc.actions_as_of(run, int(now))
    mine = ((a["kind"] == soc.ISOLATE_HOST) & (a["target"] == host)) | \
           ((a["kind"] == soc.RESET_ACCOUNT) & (a["target"] == account))
    a = a[mine & (a["start_at"] <= int(t_hi)) & (a["end_at"] > int(t_lo))]
    return a.sort_values(["start_at", "kind", "target"])[cols].reset_index(drop=True)


def _kept(cur, run: soc.SocRun | None, alias: str, d_lo: int, d_hi: int) -> str:
    """SQL condition, true for a logon of `alias` (a logon_proc table) on days d_lo..d_hi that the run's cut-offs did
    not block. Which logons are blocked is soc_state.blocked_sql's, run once on the few logons it can mark (by a reset
    account, from or to an isolated host, or in the second of an eradicated logon) and kept in a table of the
    cursor's own, soc_blocked; the condition looks a logon up there. blocked_sql on every logon tests each against
    every cut-off, which takes seconds on a shared server's hundreds of thousands. The run's tables are registered on
    `cur` (soc_state.register). Always true without the replay or a cut-off."""
    if run is None or (run.actions.empty and run.eradicated.empty):
        return "TRUE"
    soc.register(cur, run)
    targets = "SELECT target FROM soc_actions WHERE kind = '{}'"
    cur.execute(f"""
        CREATE OR REPLACE TEMP TABLE soc_maybe AS
        SELECT time, src_user, src_comp, dst_comp FROM logon_proc
        WHERE day BETWEEN {int(d_lo)} AND {int(d_hi)}
          AND (src_user IN ({targets.format(soc.RESET_ACCOUNT)}) OR src_comp IN ({targets.format(soc.ISOLATE_HOST)})
               OR dst_comp IN ({targets.format(soc.ISOLATE_HOST)}) OR time IN (SELECT time FROM soc_eradicated))""")
    cur.execute(f"CREATE OR REPLACE TEMP TABLE soc_blocked AS "
                f"SELECT DISTINCT * FROM soc_maybe m WHERE {soc.blocked_sql('m')}")
    return (f"NOT EXISTS (SELECT 1 FROM soc_blocked b WHERE b.time = {alias}.time AND b.src_user = {alias}.src_user "
            f"AND b.src_comp = {alias}.src_comp AND b.dst_comp = {alias}.dst_comp)")


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")
