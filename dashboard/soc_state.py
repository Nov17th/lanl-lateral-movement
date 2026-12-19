"""The closed-loop SOC replay as the views read it (docs/soc-loop.md).

dashboard/soc_replay.py plays the 58 days: V3's alerts are investigated, by the analyst on duty or the automatic
team; a malicious verdict resets accounts and isolates hosts, and they come back after recovery. A view shows the
run at the clock: the alerts raised by then and what the analyst knows of them, the actions taken by then, and the
logs without the logons those actions blocked.

A logon is blocked when it is by a cut-off account, or from or to a cut-off host, while the action is in force; or
when it is a red team logon by that account or from that host at any time after the action started, since the
attacker lost that foothold for good. The first follows from `actions`; the second is listed in `eradicated`, so
views never need the labels.

Pure pandas, so views and tests use it without Streamlit or data.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

EVENT_KEY = ["time", "src_user", "src_comp", "dst_comp"]  # a logon, as in analysis/spread.py's remote_logon
COLUMNS = {
    "alerts": ["alert_id", "kind", "entity", "day", "hour", "raised_at", "verdict_at", "verdict"],
    "actions": ["action_id", "alert_id", "kind", "target", "start_at", "end_at"],
    "eradicated": [*EVENT_KEY, "action_id"],
    "confirmed": [*EVENT_KEY, "alert_id", "confirmed_at"],
}
INVESTIGATING, OPEN, MALICIOUS, BENIGN = "investigating", "awaiting decision", "malicious", "benign"
AUTO, MANUAL = "auto", "manual"  # the automatic team, or the analyst on duty at the dashboard
RESET_ACCOUNT, ISOLATE_HOST = "reset_account", "isolate_host"
IN_FORCE, LIFTED = "in force", "lifted"


@dataclass(frozen=True)
class SocRun:
    run_id: str  # the budget schedule in words
    alerts: pd.DataFrame
    actions: pd.DataFrame
    eradicated: pd.DataFrame
    confirmed: pd.DataFrame
    mode: str = AUTO


def alerts_as_of(run, now):
    """Alerts raised by `now`. status is what the analyst knows then: until verdict_at, investigating (the
    automatic team) or awaiting decision (the analyst on duty); then the verdict. The verdict column itself is left
    out, so a view cannot show it early."""
    a = run.alerts[run.alerts["raised_at"] <= now].copy()
    a["status"] = a["verdict"].where(a["verdict_at"] <= now, OPEN if run.mode == MANUAL else INVESTIGATING)
    return a.drop(columns="verdict")


def actions_as_of(run, now):
    """Actions taken by `now`; state is 'in force' until the account or host is back at `end_at`."""
    a = run.actions[run.actions["start_at"] <= now].copy()
    a["state"] = (a["end_at"] > now).map({True: IN_FORCE, False: LIFTED})
    return a


def in_force(run, now, kind):
    """Accounts (kind RESET_ACCOUNT) or hosts (ISOLATE_HOST) cut off at `now`."""
    return set(in_force_until(run, now, kind))


def in_force_until(run, now, kind):
    """{account or host: when it is back} for those cut off at `now`, by kind as in_force."""
    a = run.actions
    a = a[(a["kind"] == kind) & (a["start_at"] <= now) & (a["end_at"] > now)]
    return {str(k): int(v) for k, v in a.groupby("target")["end_at"].max().items()}


def _in_force_rows(keys, t, actions):
    """Positions i where keys[i] is the target of one of these actions in force at t[i]."""
    pos = np.flatnonzero(keys.isin(actions["target"]).to_numpy())
    m = pd.DataFrame({"target": keys.to_numpy()[pos], "t": t[pos], "pos": pos}).merge(
        actions[["target", "start_at", "end_at"]], on="target")
    return m.loc[(m["t"] >= m["start_at"]) & (m["t"] < m["end_at"]), "pos"].to_numpy()


def drop_blocked(df, run, time="time", user="src_user", src="src_comp", dst="dst_comp"):
    """df without the logons this run's actions blocked. Pass the column names when df names them differently."""
    if df.empty:
        return df
    a = run.actions
    resets, isolations = a[a["kind"] == RESET_ACCOUNT], a[a["kind"] == ISOLATE_HOST]
    t = df[time].to_numpy()
    hit = np.zeros(len(df), dtype=bool)
    for col, acts in ((user, resets), (src, isolations), (dst, isolations)):
        hit[_in_force_rows(df[col], t, acts)] = True
    if not run.eradicated.empty:
        cols = [time, user, src, dst]
        pos = np.flatnonzero(df[time].isin(run.eradicated["time"]).to_numpy())
        keys = run.eradicated[EVENT_KEY].drop_duplicates().set_axis(cols, axis=1)
        m = df.iloc[pos][cols].assign(pos=pos).merge(keys, on=cols)
        hit[m["pos"].to_numpy()] = True
    return df[~hit]


def register(con, run):
    """Give a DuckDB connection this run's actions and eradicated logons, as soc_actions and soc_eradicated."""
    con.register("soc_actions", run.actions)
    con.register("soc_eradicated", run.eradicated)


def blocked_sql(alias, time="time", user="src_user", src="src_comp", dst="dst_comp"):
    """SQL condition, true for a blocked logon of the table aliased `alias`. After register():
    ... FROM logons l WHERE NOT ({blocked_sql('l')})"""
    t, u, s, d = (f"{alias}.{c}" for c in (time, user, src, dst))
    cut = ("EXISTS (SELECT 1 FROM soc_actions a WHERE a.kind = '{}' AND a.target = {} "
           f"AND {t} >= a.start_at AND {t} < a.end_at)")
    return " OR ".join([
        cut.format(RESET_ACCOUNT, u), cut.format(ISOLATE_HOST, s), cut.format(ISOLATE_HOST, d),
        f"EXISTS (SELECT 1 FROM soc_eradicated e WHERE e.time = {t} AND e.src_user = {u} "
        f"AND e.src_comp = {s} AND e.dst_comp = {d})"])


def confirmed_as_of(run, now):
    """Logons confirmed malicious by `now`. From confirmed_at on they leave every baseline and training window."""
    return run.confirmed[run.confirmed["confirmed_at"] <= now]


def synthetic_run():
    """An invented run to build views against before the replay has run on real data. Account U_SYN_01 raises an
    alert for day 2 00:00-01:00 and is found malicious an hour later: it is reset for an hour and its source C_SYN_02
    is isolated for a day. Host C_SYN_03 raises an alert for the next hour and is found benign."""
    d2 = 86400
    alerts = pd.DataFrame(
        [("A1", "account", "U_SYN_01", 2, 0, d2 + 3600, d2 + 7200, MALICIOUS),
         ("A2", "host", "C_SYN_03", 2, 1, d2 + 7200, d2 + 10800, BENIGN)], columns=COLUMNS["alerts"])
    actions = pd.DataFrame(
        [("A1-1", "A1", RESET_ACCOUNT, "U_SYN_01", d2 + 7200, d2 + 10800),
         ("A1-2", "A1", ISOLATE_HOST, "C_SYN_02", d2 + 7200, 2 * d2 + 7200)], columns=COLUMNS["actions"])
    eradicated = pd.DataFrame([(3 * d2 + 100, "U_SYN_01", "C_SYN_02", "C_SYN_06", "A1-1")],
                              columns=COLUMNS["eradicated"])
    confirmed = pd.DataFrame(
        [(d2 + 1000, "U_SYN_01", "C_SYN_02", "C_SYN_03", "A1", d2 + 7200),
         (d2 + 2000, "U_SYN_01", "C_SYN_02", "C_SYN_04", "A1", d2 + 7200)], columns=COLUMNS["confirmed"])
    return SocRun("synthetic", alerts, actions, eradicated, confirmed)
