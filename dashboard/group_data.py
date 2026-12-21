"""Data for V6: which machine groups did the accounts in a spread reach? No Streamlit in this module.

The spread is the team's tree (analysis/spread.py, the one V5 draws), as known at the dashboard's clock (`now`):
hop 1 is every remote logon from the alerted host, or by the alerted account, from LOOK_BACK_H (24 h) before the
alert, or from the first second of the data when there is no alert (V5's live start, tree_start); later hops only
new edges (an account's first remote logon to a host) within WINDOW_H (24 h) after the source host was reached; each
host once, at its earliest time. Nothing after `now` is used: a reached host's new-process
flag stays unknown until the 10-min window after the logon that reached it has ended.
With the closed-loop SOC replay (docs/soc-loop.md), the tree leaves out the logons its cut-offs blocked, as V5's does,
and each reached host carries until when the SOC keeps it isolated, for those isolated at `now`.
The machine groups follow the clock too: at `now` on day d, the map of day d, built at 00:00 from days d-14 .. d-1
only, its server list included (MAP, from analysis/machine_groups_rolling.py). Day 1 has no map: every host is
ungrouped. A map built from all 58 days would use logons that have not happened yet at `now`.

Reads   <out>/analysis/spread/remote_logon.parquet                              from analysis/spread.py
        <data>/curated/tv6/b4_rolling/host_group_by_day.parquet, b4_rolling_summary.json
                                                                                from analysis/machine_groups_rolling.py
        <data>/curated/tv6/logon_proc/, proc_new_flags.parquet                  from pipeline/run_logon_proc.py
<out> is LANL_OUT, as for V5 (dashboard/spread_data.data_root); <data> is the same folder unless LANL_DATA points to a
separate copy of TV6's tables (dashboard/process_data.tv6_root).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from analysis.spread import open_remote_logon
from dashboard import soc_state as soc
from dashboard.process_data import WARMUP_DAYS, WINDOW_S   # one definition, shared with the process tab
from dashboard.spread_data import events as spread_events
from dashboard.spread_data import remote_logon_path, start_of, tree_at, without_blocked

SERVERS = "Shared servers"
UNGROUPED = "Ungrouped hosts"
KIND_COLUMN = {"server": SERVERS, "small": UNGROUPED, "single": UNGROUPED, "no_logons": UNGROUPED}
MAP_DAYS = 14                       # 14 days are steadier from one day to the next than 7 (the report)
MAP = f"past {MAP_DAYS} d, window servers"   # the maps V6 reads, from analysis/machine_groups_rolling.py
MAP_COLUMNS = ["host", "kind", "group_id", "group_size"]

REQUIRED = {
    "host_group_by_day": Path("curated/tv6/b4_rolling/host_group_by_day.parquet"),
    "summary": Path("curated/tv6/b4_rolling/b4_rolling_summary.json"),
    "logon_proc": Path("curated/tv6/logon_proc"),
    "proc_new_flags": Path("curated/tv6/proc_new_flags.parquet"),
}
TREE_TABLE = Path("analysis/spread/remote_logon.parquet")   # under LANL_OUT, built by analysis/spread.py


def missing_inputs(root: Path, out: Path | None) -> list[str]:
    """Inputs not found, as paths: the group and process tables under root, the tree's logon table under out."""
    missing = [str(Path(root) / rel) for rel in REQUIRED.values() if not (Path(root) / rel).exists()]
    if out is None or not remote_logon_path(out).exists():
        missing.append(str(remote_logon_path(out)) if out is not None else f"<LANL_OUT>/{TREE_TABLE.as_posix()}")
    return missing


def clock(seconds: int) -> str:
    """LANL relative seconds -> 'day N hh:mm' (relative day and time, not a calendar date)."""
    s = int(seconds) - 1
    return f"day {s // 86400 + 1} {s % 86400 // 3600:02d}:{s % 3600 // 60:02d}"


@dataclass
class Spread:
    seed: str
    t0: int                    # where the tree starts: LOOK_BACK_H before the alert; 1 without an alert (live)
    hosts: pd.DataFrame        # one row per reached host: host, t, hop, via_user, via_host, kind, column, group_size,
                               # new_proc (True/False; NA = no proc data that day, host still in its proc warm-up, or
                               # the 10-min window after the logon not over at now), isolated_until (when the SOC
                               # brings it back, for a host isolated at now; NA otherwise)
    matrix: pd.DataFrame       # long: account, column, n_hosts, n_new_proc, n_isolated, first_t, hosts
    columns: list[str]         # group columns in order of first contact, then servers, then ungrouped
    accounts: list[str]        # accounts in order of first contact
    seed_type: str = "host"    # "host" or "user" (an account)
    map_day: int | None = None                  # the day whose group map is used: the day of now
    map_window: tuple[int, int] | None = None   # the days that map is built from; None: no map that day (day 1)


def day_of(seconds: int) -> int:
    return (int(seconds) - 1) // 86400 + 1


def tree_start(t_alert: int | None) -> int:
    """Where the tree starts: LOOK_BACK_H before the alert (spread_data.start_of); with no alert (t_alert None, V5's
    live start, which V6 shares), the first second of the data, as V5's render_spread does."""
    return 1 if t_alert is None else start_of(t_alert)


class GroupStore:
    """Read-only access to the daily group maps, the logon table with processes and the tree's remote logons. One
    DuckDB connection; every query runs on its own cursor, so concurrent Streamlit sessions do not share state."""

    def __init__(self, root: Path, out: Path):
        self.root, self.out = Path(root), Path(out)
        missing = missing_inputs(self.root, self.out)
        if missing:
            raise FileNotFoundError(f"missing: {', '.join(missing)}")
        maps = pd.read_parquet(self.root / REQUIRED["host_group_by_day"], filters=[("map", "==", MAP)],
                               columns=["day", "window_first", "window_last", *MAP_COLUMNS])
        self.maps = {int(d): g[MAP_COLUMNS].reset_index(drop=True) for d, g in maps.groupby("day")}
        self.windows = {int(d): (int(g["window_first"].iat[0]), int(g["window_last"].iat[0]))
                        for d, g in maps.groupby("day")}
        self.summary = json.loads((self.root / REQUIRED["summary"]).read_text())
        self._logons = _sql_path(self.root / REQUIRED["logon_proc"] / "day=*" / "*.parquet")
        self._flags = _sql_path(self.root / REQUIRED["proc_new_flags"])
        self.con = duckdb.connect()
        open_remote_logon(self.con, remote_logon_path(self.out))

    def events(self, seed_type: str, seed: str, start: int) -> list:
        """The logons that can carry the spread from this seed, from start on (analysis.spread.tree_events)."""
        return spread_events(self.con, seed_type, seed, int(start))

    def spread(self, seed_type: str, seed: str, t_alert: int | None, now: int, evts: list | None = None,
               run: soc.SocRun | None = None) -> Spread:
        """The tree for an alert on seed (a host or an account) at t_alert, as known at now: every hop, each host at
        its earliest time. t_alert None: no alert, the tree from the first second of the data (tree_start).
        evts: self.events(seed_type, seed, tree_start(t_alert)), when the caller has them cached.
        run: the SOC replay's run; the tree then leaves out the logons its cut-offs blocked."""
        start = tree_start(t_alert)
        if evts is None:
            evts = self.events(seed_type, seed, start)
        nodes = tree_at(without_blocked(evts, run), seed_type, seed, start, int(now))
        reached = pd.DataFrame({
            "host": nodes["host"].astype(str), "t": nodes["t_reached"].astype("int64"),
            "hop": nodes["hop"].astype("int64"), "via_user": nodes["src_user"].astype(str),
            "via_host": nodes["src_comp"].astype(str)})
        isolated = soc.in_force_until(run, int(now), soc.ISOLATE_HOST) if run is not None else None
        day = day_of(now)
        sp = assemble(seed, start, self._with_proc(reached), self.map_on(day), seed_type, now=int(now),
                      isolated=isolated)
        sp.map_day, sp.map_window = day, self.windows.get(day)
        return sp

    def map_on(self, day: int) -> pd.DataFrame:
        """The group map an analyst has on that day (host, kind, group_id, group_size); empty on a day without one."""
        return self.maps.get(int(day), pd.DataFrame(columns=MAP_COLUMNS))

    def group_summary(self, day: int) -> pd.DataFrame:
        """One row per group of that day's map: group_id, n_hosts."""
        m = self.map_on(day)
        return (m[m["kind"] == "group"].groupby("group_id").size().rename("n_hosts").reset_index()
                if len(m) else pd.DataFrame({"group_id": pd.Series(dtype=str), "n_hosts": pd.Series(dtype=int)}))

    def _with_proc(self, reached: pd.DataFrame) -> pd.DataFrame:
        """Per reached host: proc data that day (proc_day), new processes within 10 min after the logon that reached
        it (n_new, from logon_proc) and the host's first proc day (host_first_day)."""
        if reached.empty:
            return reached
        days = ", ".join(str(d) for d in sorted({(int(t) - 1) // 86400 + 1 for t in reached["t"]}))
        cur = self.con.cursor()
        try:
            cur.register("reached", reached)
            return cur.execute(f"""
                WITH l AS (SELECT time, src_user, src_comp, dst_comp, dst_proc_day, n_new_mature_10m
                           FROM read_parquet('{self._logons}', hive_partitioning = true) WHERE day IN ({days})),
                     hf AS (SELECT comp, min(host_first_day) AS host_first_day FROM read_parquet('{self._flags}')
                            WHERE comp IN (SELECT host FROM reached) GROUP BY comp)
                SELECT r.host, r.t, r.hop, r.via_user, r.via_host,
                       max(l.dst_proc_day) AS proc_day, max(l.n_new_mature_10m) AS n_new,
                       min(hf.host_first_day) AS host_first_day
                FROM reached r
                LEFT JOIN l ON l.time = r.t AND l.src_user = r.via_user AND l.src_comp = r.via_host
                           AND l.dst_comp = r.host
                LEFT JOIN hf ON hf.comp = r.host
                GROUP BY ALL ORDER BY r.t, r.host""").df()
        finally:
            cur.close()

    def group_table(self, sp: Spread) -> pd.DataFrame:
        return group_table(sp, self.group_summary(sp.map_day))


def assemble(seed: str, t0: int, reached: pd.DataFrame, host_group: pd.DataFrame,
             seed_type: str = "host", now: int | None = None, isolated: dict | None = None) -> Spread:
    """Reached hosts -> long account x column matrix. Pure pandas, so it is unit-tested without data. now: the clock;
    a host reached less than WINDOW_S before it has no new-process flag yet. isolated: {host: when it is back} for the
    hosts the SOC keeps isolated at now (soc_state.in_force_until)."""
    hg = host_group.set_index("host")
    h = reached.copy()
    h["kind"] = h["host"].map(hg["kind"]).astype("object").fillna("no_logons")
    h["group_id"] = h["host"].map(hg["group_id"])
    h["group_size"] = h["host"].map(hg["group_size"])
    h["column"] = [g if k == "group" else KIND_COLUMN.get(k, UNGROUPED) for g, k in zip(h["group_id"], h["kind"])]
    na = pd.Series(pd.NA, index=h.index)
    proc_day, n_new, hfd = (h[c] if c in h else na for c in ("proc_day", "n_new", "host_first_day"))
    day = (h["t"].astype("int64") - 1) // 86400 + 1 if len(h) else na
    # unknown, not "no": no proc data that day, the host is still in its proc warm-up (n_new_mature is 0 there), or
    # the window after the logon is not over at now (what starts in it is not known yet)
    still_open = (h["t"].astype("int64") + WINDOW_S > now if now is not None and len(h)
                  else pd.Series(False, index=h.index))
    h["new_proc"] = [pd.NA if o or pd.isna(p) or int(p) == 0 or pd.isna(n) or pd.isna(f)
                     or int(d) - int(f) < WARMUP_DAYS else bool(int(n) > 0)
                     for o, p, n, f, d in zip(still_open, proc_day, n_new, hfd, day)]
    h = h.drop(columns=[c for c in ("proc_day", "n_new", "host_first_day") if c in h])
    h["isolated_until"] = h["host"].map(isolated or {}).astype("Int64")
    if h.empty:
        empty = pd.DataFrame(columns=["account", "column", "n_hosts", "n_new_proc", "n_isolated", "first_t", "hosts"])
        return Spread(seed, t0, h, empty, [], [], seed_type)
    m = (h.assign(new=h["new_proc"].fillna(False).astype(bool), cut=h["isolated_until"].notna())
         .groupby(["via_user", "column"], as_index=False)
         .agg(n_hosts=("host", "size"), n_new_proc=("new", "sum"), n_isolated=("cut", "sum"), first_t=("t", "min"),
              hosts=("host", lambda s: ", ".join(sorted(s, key=lambda x: (len(x), x))))))
    m = m.rename(columns={"via_user": "account"})
    first_col = h.groupby("column")["t"].min()
    groups = [c for c in first_col.sort_values(kind="stable").index if c not in (SERVERS, UNGROUPED)]
    columns = groups + [c for c in (SERVERS, UNGROUPED) if c in first_col.index]
    accounts = h.groupby("via_user")["t"].min().sort_values(kind="stable").index.tolist()
    return Spread(seed, t0, h, m, columns, accounts, seed_type)


def group_table(sp: Spread, group_summary: pd.DataFrame) -> pd.DataFrame:
    """One row per column of the matrix: the isolation decision table. Groups first, ranked by hosts reached
    (then first contact); servers and ungrouped hosts last, since they are not one isolatable unit."""
    h = sp.hosts
    if h.empty:
        return pd.DataFrame()
    gs = group_summary.set_index("group_id")
    rows = []
    for col, sub in h.groupby("column"):
        is_group = col not in (SERVERS, UNGROUPED)
        with_proc = sub["new_proc"].notna()
        rows.append({
            "column": col, "is_group": is_group,
            "hosts_in_group": int(gs.loc[col, "n_hosts"]) if is_group and col in gs.index else None,
            "hosts_reached": int(len(sub)),
            "share_reached": round(len(sub) / float(gs.loc[col, "n_hosts"]), 3) if is_group and col in gs.index else None,
            "reached_with_proc_data": int(with_proc.sum()),
            "reached_new_process": int(sub.loc[with_proc, "new_proc"].astype(bool).sum()),
            "isolated_now": int(sub["isolated_until"].notna().sum()),
            "accounts": int(sub["via_user"].nunique()),
            "first_t": int(sub["t"].min()),
            "first_reached": clock(int(sub["t"].min())),
            "hosts": ", ".join(sorted(sub["host"], key=lambda x: (len(x), x))),
        })
    t = pd.DataFrame(rows)
    t = t.sort_values(["is_group", "hosts_reached", "first_t"], ascending=[False, False, True], kind="stable")
    t["cumulative_hosts_to_isolate"] = t["hosts_in_group"].where(t["is_group"]).cumsum()
    return t.reset_index(drop=True)


def evidence(summary: dict, map_name: str = MAP) -> pd.DataFrame:
    """Same-day evaluation split by groups touched, each event on its own day's map; V6's maps by default."""
    rows = summary.get("evaluation_by_groups_touched", [])
    return pd.DataFrame([r for r in rows if r.get("map") == map_name])


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")
