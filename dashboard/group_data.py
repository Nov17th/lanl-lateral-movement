"""Data for V6: which machine groups did the accounts in a spread reach? No Streamlit in this module.

Reads from a data root (environment variable LANL_DATA):
  <root>/curated/tv6/b4/{host_group,group_summary}.parquet, b4_summary.json   from analysis/machine_groups.py
  <root>/curated/tv6/logon_proc/, proc_new_flags.parquet                      from pipeline/run_logon_proc.py

The tree is spread() from checks/lanl_spread_check.py, run over logon_proc, which holds the same remote human
logons as that script's remote_logons table, so V5 and V6 see the same tree. Default: 2 hops, 24 h window,
9 h look-back before the alert.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

LOOKBACK_S = 9 * 3600      # look back 9 h before the seed time (C17693 moved up to 8 h 45 before its first label)
DEPTH = 2                  # hops
WINDOW_H = 24              # a reached host passes the spread on within 24 h
WARMUP_DAYS = 3            # a process counts as new only once the host has >= 3 days of proc history
SERVERS = "Shared servers"
UNGROUPED = "Ungrouped hosts"
KIND_COLUMN = {"server": SERVERS, "small": UNGROUPED, "single": UNGROUPED, "no_logons": UNGROUPED}

REQUIRED = {
    "host_group": Path("curated/tv6/b4/host_group.parquet"),
    "group_summary": Path("curated/tv6/b4/group_summary.parquet"),
    "summary": Path("curated/tv6/b4/b4_summary.json"),
    "logon_proc": Path("curated/tv6/logon_proc"),
    "proc_new_flags": Path("curated/tv6/proc_new_flags.parquet"),
}


def data_root_from_env(var: str = "LANL_DATA") -> Path | None:
    value = os.environ.get(var)
    return Path(value) if value else None


def missing_inputs(root: Path) -> list[str]:
    return [str(rel) for rel in REQUIRED.values() if not (Path(root) / rel).exists()]


def default_checks_dir() -> Path:
    """<repo>/checks, which holds lanl_spread_check.py."""
    return Path(__file__).resolve().parent.parent / "checks"


def load_spread_fn(checks_dir: Path):
    """spread(con, seed, t0, depth, window_h, new_only) from checks/lanl_spread_check.py, imported, not copied."""
    path = Path(checks_dir) / "lanl_spread_check.py"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing (V6 builds its tree with its spread())")
    if str(checks_dir) not in sys.path:
        sys.path.insert(0, str(checks_dir))          # it imports lanl_check from the same folder
    spec = importlib.util.spec_from_file_location("lanl_spread_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.spread


def clock(seconds: int) -> str:
    """LANL relative seconds -> 'day N hh:mm' (relative day and time, not a calendar date)."""
    s = int(seconds) - 1
    return f"day {s // 86400 + 1} {s % 86400 // 3600:02d}:{s % 3600 // 60:02d}"


@dataclass
class Spread:
    seed: str
    t0: int                    # first logon time the tree may use (seed time minus look-back)
    hosts: pd.DataFrame        # one row per reached host: host, t, hop, via_user, via_host, kind, column, group_size,
                               # new_proc (True/False; NA = no proc data that day or host still in its proc warm-up)
    matrix: pd.DataFrame       # long: account, column, n_hosts, n_new_proc, first_t, hosts
    columns: list[str]         # group columns in order of first contact, then servers, then ungrouped
    accounts: list[str]        # accounts in order of first contact


class GroupStore:
    """Read-only access to the group map and the logon table. Every tree runs on its own DuckDB connection
    (spread() creates a temp table), so concurrent Streamlit sessions do not share state."""

    def __init__(self, root: Path, checks_dir: Path | None = None):
        self.root = Path(root)
        missing = missing_inputs(self.root)
        if missing:
            raise FileNotFoundError(f"missing under {self.root}: {', '.join(missing)}")
        self.spread_fn = load_spread_fn(checks_dir or default_checks_dir())
        self.host_group = pd.read_parquet(self.root / REQUIRED["host_group"])
        self.group_summary = pd.read_parquet(self.root / REQUIRED["group_summary"])
        self.summary = json.loads((self.root / REQUIRED["summary"]).read_text())
        self._logons = _sql_path(self.root / REQUIRED["logon_proc"] / "day=*" / "*.parquet")
        self._flags = _sql_path(self.root / REQUIRED["proc_new_flags"])

    def _con(self, t_lo: int | None = None, t_hi: int | None = None):
        con = duckdb.connect()
        where = []
        if t_lo is not None:
            where.append(f"time >= {int(t_lo)}")
        if t_hi is not None:
            where.append(f"time <= {int(t_hi)}")
        cond = ("WHERE " + " AND ".join(where)) if where else ""
        con.execute(f"""CREATE VIEW logons AS SELECT * FROM read_parquet('{self._logons}', hive_partitioning = true) {cond}""")
        # column names spread() expects; is_new is only read by its new-edges-only variants, which V6 does not offer
        con.execute("CREATE VIEW rl AS SELECT time, src_user AS u, src_comp AS s, dst_comp AS d, "
                    "CAST(NULL AS BOOLEAN) AS is_new FROM logons")
        return con

    def seed_for_user(self, user: str, time_seconds: int) -> str | None:
        """A V3 user alert carries an account, not a host: seed from the host it logged on from most in that
        relative hour (primary_src_comp in the alert table is chosen the same way)."""
        hour_lo = (int(time_seconds) - 1) // 3600 * 3600 + 1
        con = self._con(hour_lo, hour_lo + 3599)
        try:
            rows = con.execute("""SELECT src_comp, count(*) AS n FROM logons WHERE src_user = ?
                                  GROUP BY src_comp ORDER BY n DESC, length(src_comp), src_comp LIMIT 1""",
                               [user]).fetchall()
        finally:
            con.close()
        return rows[0][0] if rows else None

    def spread(self, seed: str, seed_time: int, depth: int = DEPTH, window_h: float = WINDOW_H,
               lookback_s: int = LOOKBACK_S, horizon_s: int | None = None) -> Spread:
        t0 = max(1, int(seed_time) - int(lookback_s))
        con = self._con(t0, None if horizon_s is None else t0 + int(horizon_s))
        try:
            self.spread_fn(con, seed, t0, depth, window_h, False)
            reached = con.execute(f"""
                SELECT r.host, r.t, r.hop, r.via_user, r.via_host,
                       max(l.dst_proc_day) AS proc_day, max(l.n_new_mature_10m) AS n_new,
                       min(hf.host_first_day) AS host_first_day
                FROM reach r
                LEFT JOIN logons l ON l.time = r.t AND l.src_user = r.via_user AND l.src_comp = r.via_host
                                  AND l.dst_comp = r.host
                LEFT JOIN (SELECT comp, min(host_first_day) AS host_first_day
                           FROM read_parquet('{self._flags}') GROUP BY comp) hf ON hf.comp = r.host
                WHERE r.hop > 0
                GROUP BY ALL ORDER BY r.t, r.host""").df()
        finally:
            con.close()
        return assemble(seed, t0, reached, self.host_group)

    def group_table(self, sp: Spread) -> pd.DataFrame:
        return group_table(sp, self.group_summary)


def assemble(seed: str, t0: int, reached: pd.DataFrame, host_group: pd.DataFrame) -> Spread:
    """Reached hosts -> long account x column matrix. Pure pandas, so it is unit-tested without data."""
    hg = host_group.set_index("host")
    h = reached.copy()
    h["kind"] = h["host"].map(hg["kind"]).fillna("no_logons")
    h["group_id"] = h["host"].map(hg["group_id"])
    h["group_size"] = h["host"].map(hg["group_size"])
    h["column"] = [g if k == "group" else KIND_COLUMN.get(k, UNGROUPED) for g, k in zip(h["group_id"], h["kind"])]
    na = pd.Series(pd.NA, index=h.index)
    proc_day, n_new, hfd = (h[c] if c in h else na for c in ("proc_day", "n_new", "host_first_day"))
    day = (h["t"].astype("int64") - 1) // 86400 + 1 if len(h) else na
    # unknown, not "no": no proc data that day, or the host is still in its proc warm-up (n_new_mature is 0 there)
    h["new_proc"] = [pd.NA if pd.isna(p) or int(p) == 0 or pd.isna(n) or pd.isna(f) or int(d) - int(f) < WARMUP_DAYS
                     else bool(int(n) > 0) for p, n, f, d in zip(proc_day, n_new, hfd, day)]
    h = h.drop(columns=[c for c in ("proc_day", "n_new", "host_first_day") if c in h])
    if h.empty:
        empty = pd.DataFrame(columns=["account", "column", "n_hosts", "n_new_proc", "first_t", "hosts"])
        return Spread(seed, t0, h, empty, [], [])
    m = (h.assign(new=h["new_proc"].fillna(False).astype(bool))
         .groupby(["via_user", "column"], as_index=False)
         .agg(n_hosts=("host", "size"), n_new_proc=("new", "sum"), first_t=("t", "min"),
              hosts=("host", lambda s: ", ".join(sorted(s, key=lambda x: (len(x), x))))))
    m = m.rename(columns={"via_user": "account"})
    first_col = h.groupby("column")["t"].min()
    groups = [c for c in first_col.sort_values(kind="stable").index if c not in (SERVERS, UNGROUPED)]
    columns = groups + [c for c in (SERVERS, UNGROUPED) if c in first_col.index]
    accounts = h.groupby("via_user")["t"].min().sort_values(kind="stable").index.tolist()
    return Spread(seed, t0, h, m, columns, accounts)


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
            "accounts": int(sub["via_user"].nunique()),
            "first_t": int(sub["t"].min()),
            "first_reached": clock(int(sub["t"].min())),
            "hosts": ", ".join(sorted(sub["host"], key=lambda x: (len(x), x))),
        })
    t = pd.DataFrame(rows)
    t = t.sort_values(["is_group", "hosts_reached", "first_t"], ascending=[False, False, True], kind="stable")
    t["cumulative_hosts_to_isolate"] = t["hosts_in_group"].where(t["is_group"]).cumsum()
    return t.reset_index(drop=True)


def evidence(summary: dict, map_name: str = "days 31-58") -> pd.DataFrame:
    """Same-day evaluation split by groups touched; the conservative days 31-58 map by default."""
    rows = summary.get("evaluation_by_groups_touched", [])
    return pd.DataFrame([r for r in rows if r.get("map") == map_name])


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")
