#!/usr/bin/env python3
"""Build the inputs of the closed-loop SOC replay once, then replay and check it (docs/soc-loop.md).

    python analysis/soc_inputs.py --out <out> [--memory-limit 8GB] [--rebuild] [--reports reports/soc]

Reads   <out>/analysis/spread/remote_logon.parquet   built here from clean/auth if missing, as analysis/spread.py does
        <out>/redteam/day=N/*.parquet                labels: which accounts and hosts the replay can cut off
        <out>/tv4/alerts_*.parquet                   V3's scores, for the replay
Writes  <out>/analysis/soc/touch.parquet             every logon by a red team account, or from or to a red team
                                                     source host, with is_rt for the red team's own
        <out>/analysis/soc/entity_hours.parquet      logons per (role, entity, hour) for the entity-hours in touch
        <reports>/replay_metrics.csv                 counts only: one row per budget and sensitivity run

Checks, each PASS or FAIL:
  the replay's blocking rule and soc_state.drop_blocked agree on every logon of touch;
  a scan of every logon in remote_logon (soc_state.blocked_sql) blocks exactly the logons blocked in touch;
  every confirmed logon is a red team logon, and every action targets a red team account or source host.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.feature_spec import DAY_SECONDS  # noqa: E402
from analysis.spread import build_remote_logon, open_redteam, open_remote_logon, sql_path  # noqa: E402
from dashboard import soc_replay as sr  # noqa: E402
from dashboard import soc_state as soc  # noqa: E402

RED_TEAM_SQL = 'SELECT DISTINCT CAST(time AS BIGINT) AS time, "user" AS src_user, src_comp, dst_comp FROM redteam'
TOUCH_SQL = """
SELECT CAST(l.time AS BIGINT) AS time, l.src_user, l.src_comp, l.dst_comp,
       EXISTS (SELECT 1 FROM rt WHERE rt.time = l.time AND rt.src_user = l.src_user
               AND rt.src_comp = l.src_comp AND rt.dst_comp = l.dst_comp) AS is_rt
FROM remote_logon l
WHERE l.src_user IN (SELECT src_user FROM rt) OR l.src_comp IN (SELECT src_comp FROM rt)
   OR l.dst_comp IN (SELECT src_comp FROM rt)
ORDER BY time, src_user, src_comp, dst_comp
"""
ENTITY_HOURS_SQL = """
SELECT '{role}' AS role, l.{role} AS entity, (CAST(l.time AS BIGINT) - 1) // 3600 AS hour_bin, count(*) AS n
FROM remote_logon l
JOIN (SELECT DISTINCT {role} AS entity, (time - 1) // 3600 AS hour_bin FROM touch) k
  ON l.{role} = k.entity AND (CAST(l.time AS BIGINT) - 1) // 3600 = k.hour_bin
GROUP BY ALL
"""


def build(con, folder):
    """Write touch and entity_hours from the relations remote_logon and redteam of con."""
    folder.mkdir(parents=True, exist_ok=True)
    con.execute(f"CREATE OR REPLACE TEMP TABLE rt AS {RED_TEAM_SQL}")
    con.execute(f"CREATE OR REPLACE TEMP TABLE touch AS {TOUCH_SQL}")
    con.execute(f"COPY touch TO '{sql_path(folder / 'touch.parquet')}' (FORMAT parquet, COMPRESSION zstd)")
    hours = " UNION ALL ".join(ENTITY_HOURS_SQL.format(role=r) for r in sr.ROLES)
    con.execute(f"COPY ({hours}) TO '{sql_path(folder / 'entity_hours.parquet')}' (FORMAT parquet, COMPRESSION zstd)")


def full_scan_blocked(con, run):
    """Logons of remote_logon the run blocks, counted over every logon rather than touch."""
    soc.register(con, run)
    return con.execute(f"SELECT count(*) FROM remote_logon l WHERE {soc.blocked_sql('l')}").fetchall()[0][0]


def check_run(con, run, inputs, red_team):
    """The checks of the module docstring for one run, as (name, passed, detail)."""
    by_view = ~inputs.touch.index.isin(soc.drop_blocked(inputs.touch, run).index)
    by_replay = sr.blocked_by_replay(run, inputs)
    n_touch, n_scan = int(by_view.sum()), full_scan_blocked(con, run)
    confirmed = run.confirmed.merge(red_team, on=soc.EVENT_KEY, how="left", indicator=True)
    accounts = run.actions.loc[run.actions["kind"] == soc.RESET_ACCOUNT, "target"]
    hosts = run.actions.loc[run.actions["kind"] == soc.ISOLATE_HOST, "target"]
    targets_ok = accounts.isin(red_team["src_user"]).all() and hosts.isin(red_team["src_comp"]).all()
    return [
        ("rule", bool((by_view == by_replay).all()), f"{int((by_view != by_replay).sum())} logons differ"),
        ("full scan", n_scan == n_touch, f"blocked: {n_scan:,} in remote_logon, {n_touch:,} in touch"),
        ("labels", bool((confirmed["_merge"] == "both").all()) and bool(targets_ok),
         f"{len(run.confirmed)} confirmed, {len(run.actions)} actions"),
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit; use 14GB on a 16 GB machine")
    ap.add_argument("--rebuild", action="store_true", help="rebuild touch and entity_hours")
    ap.add_argument("--reports", default="reports/soc", help="folder for replay_metrics.csv (counts only)")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")

    rl_path = out / "analysis" / "spread" / "remote_logon.parquet"
    if not rl_path.exists():
        if not (out / "clean" / "auth").is_dir():
            sys.exit(f"{out / 'clean' / 'auth'} not found; run pipeline/run_clean_auth.py first")
        t = time.time()
        build_remote_logon(con, out, rl_path)
        print(f"Built {rl_path} [{time.time() - t:.0f}s]")
    open_remote_logon(con, rl_path)
    if not open_redteam(con, out):
        sys.exit(f"{out / 'redteam'} not found")
    folder = out / sr.SOC_DIR
    if args.rebuild or not all((folder / name).exists() for name in sr.INPUT_FILES):
        t = time.time()
        build(con, folder)
        print(f"Built {folder} [{time.time() - t:.0f}s]")
    missing = sr.missing_inputs(out)
    if missing:
        sys.exit("Missing: " + ", ".join(missing))

    inputs = sr.load_inputs(out)
    n_logons = con.execute("SELECT count(*) FROM remote_logon").fetchall()[0][0]
    print(f"Logons: {n_logons:,} in remote_logon, {len(inputs.touch):,} in touch "
          f"({int(inputs.touch['is_rt'].sum()):,} red team); entity-hours: {len(inputs.entity_hours):,}")

    base = sr.Policy()
    runs = [(f"budget {b}", ((0, b),), base) for b in sr.BUDGETS]
    runs += [("triage 4 h", sr.DEFAULT_SCHEDULE, sr.Policy(triage_s=4 * 3600)),
             ("hosts back after 72 h", sr.DEFAULT_SCHEDULE, sr.Policy(recovery_host_s=3 * DAY_SECONDS))]
    rows, done = [], {}
    for name, sched, policy in runs:
        t = time.time()
        run = sr.replay(inputs, sched, policy)
        done[name] = run
        rows.append({"run": name, "budget": sched[0][1], "triage_s": policy.triage_s,
                     "recovery_account_s": policy.recovery_account_s, "recovery_host_s": policy.recovery_host_s,
                     **sr.metrics(run, inputs), "replay_s": round(time.time() - t, 2)})
    table = pd.DataFrame(rows)
    with pd.option_context("display.width", 200, "display.max_columns", None):
        print(table.drop(columns=["triage_s", "recovery_account_s", "recovery_host_s"]).to_string(index=False))
    reports = Path(args.reports)
    reports.mkdir(parents=True, exist_ok=True)
    table.drop(columns="replay_s").to_csv(reports / "replay_metrics.csv", index=False)
    print(f"Wrote {reports / 'replay_metrics.csv'}")

    red_team = con.execute(RED_TEAM_SQL).df()
    failed = 0
    for name in ("budget 20", "budget 100"):
        t = time.time()
        for check, passed, detail in check_run(con, done[name], inputs, red_team):
            failed += not passed
            print(f"{'PASS' if passed else 'FAIL'}  {name}: {check}: {detail}")
        print(f"      [{time.time() - t:.0f}s]")
    print(f"{failed} FAIL")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
