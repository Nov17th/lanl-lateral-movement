#!/usr/bin/env python3
"""Check the CSV files of pipeline/run_quality.py against the data (read only).

    python pipeline/check_quality.py --out <LANL_OUT> [--memory-limit 8GB] [--reports reports/quality]

Prints PASS/FAIL per check and exits with 1 if any check fails. Every number is counted again from the raw or clean
layer with a query written separately from pipeline/quality/*.sql, then compared with the CSV file. A second group
compares with earlier work: the curated flow_coverage table, reports/clean/auth_clean_by_day.csv, and the figures of
the iteration log (docs/iteration_log_tv3.md, rounds 11-15).
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb
import pandas as pd

HERE = Path(__file__).resolve().parent
SOURCES = ["auth", "flows", "dns", "proc", "redteam"]


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    ap.add_argument("--reports", default=str(HERE.parent / "reports"), help="the reports folder (quality/ inside)")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)
    reports = Path(args.reports)
    qdir = reports / "quality"

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    for name in SOURCES:
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{sql_path(out / name / 'day=*' / '*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW clean AS SELECT * FROM read_parquet('{sql_path(out / 'clean/auth/day=*/*.parquet')}', hive_partitioning=true)")

    failed = []

    def check(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        if not ok:
            failed.append(name)

    def val(query):
        return con.execute(query).fetchone()[0]

    def csv(name):
        # "N/A" is a real auth_type value; pandas would read it as a missing cell
        return pd.read_csv(qdir / f"{name}.csv", keep_default_na=False, na_values=[""])

    # 1. Row counts per source and day, counted again.
    rbd = csv("rows_by_day").set_index(["source", "day"])
    for name in SOURCES:
        fresh = dict(con.execute(f"SELECT day, count(*) FROM {name} GROUP BY day").fetchall())
        bad = [d for d in range(1, 59) if int(rbd.loc[(name, d), "rows"]) != fresh.get(d, 0)]
        check(f"rows_by_day[{name}] = recount for all 58 days", not bad, f"total={sum(fresh.values()):,} bad days={bad}")

    # 2. Days with data and the shape of the coverage.
    def days(name):
        return sorted(rbd.loc[name][rbd.loc[name]["rows"] > 0].index)
    check("flows days with rows = 1-24, 27-30, 37 (iteration log round 13)",
          days("flows") == list(range(1, 25)) + [27, 28, 29, 30, 37], str(days("flows")))
    check("dns: 56 days, missing 25-26", len(days("dns")) == 56 and set(range(1, 59)) - set(days("dns")) == {25, 26})
    check("auth and proc have rows on all 58 days", len(days("auth")) == 58 and len(days("proc")) == 58)
    check("redteam: 749 rows on 18 days between 2 and 30",
          rbd.loc["redteam"]["rows"].sum() == 749 and len(days("redteam")) == 18 and days("redteam")[0] == 2 and days("redteam")[-1] == 30)

    # 3. Flows labels agree with the curated layer (step 0 of the curated layer, a different SQL file).
    flow_cov = out / "curated" / "flow_coverage.parquet"
    if flow_cov.exists():
        cur = con.execute(f"SELECT day, flow_coverage FROM read_parquet('{sql_path(flow_cov)}')").fetchall()
        bad = [d for d, label in cur if rbd.loc[("flows", d), "coverage"] != label]
        check("flows coverage labels = curated/flow_coverage for all days", not bad, f"differing days={bad}")
    else:
        print("INFO  curated/flow_coverage.parquet not found, check skipped")

    # 4. Missing cells.
    miss = csv("missing_by_column").set_index(["source", "column_name"])
    for col in ["auth_type", "logon_type"]:
        fresh = val(f"SELECT count(*) FROM auth WHERE {col} = '?'")
        check(f"missing_by_column auth.{col} '?' = recount", int(miss.loc[("auth", col), "n_question"]) == fresh, f"{fresh:,}")
    others = miss.drop([("auth", "auth_type"), ("auth", "logon_type")])
    check("no NULL, '?' or empty cell anywhere else (iteration log round 12 and 13)",
          int((others["n_null"] + others["n_question"] + others["n_empty"]).sum()) == 0)
    fresh = val("SELECT count(*) FROM auth WHERE src_user = '?' OR dst_user = '?' OR src_comp = '?' OR dst_comp = '?' OR outcome = '?' OR auth_orient = '?'")
    check("auth has no '?' in the other six text columns", fresh == 0, f"rows={fresh}")

    # 5. Time against day.
    tvd = csv("time_vs_day").set_index("source")
    for name in SOURCES:
        fresh = val(f"SELECT count(*) FROM {name} WHERE (time - 1) // 86400 + 1 <> day")
        check(f"time_vs_day[{name}] = recount", int(tvd.loc[name, "rows_time_outside_day"]) == fresh, f"outside={fresh}")

    # 6. Duplicates. Whole-source distinct counts are cheap for the small sources; auth, flows and proc are checked on
    # the days that matter (a thin day, a full day, the two proc days with twice the rows).
    dup = csv("duplicates_by_day").set_index(["source", "day"])
    for name in ["redteam", "dns"]:
        fresh = val(f"SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM {name})) FROM {name}")
        check(f"duplicates[{name}] = recount over all days", int(dup.loc[name]["dup_rows"].sum()) == fresh, f"dup rows={fresh}")
    check("redteam has 34 duplicate rows (iteration log round 13)", int(dup.loc["redteam"]["dup_rows"].sum()) == 34)
    for name, day in [("proc", 15), ("proc", 51), ("proc", 1), ("flows", 1), ("flows", 24), ("auth", 1), ("auth", 58)]:
        fresh = val(f"SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM {name} WHERE day = {day})) FROM {name} WHERE day = {day}")
        check(f"duplicates[{name}, day {day}] = recount", int(dup.loc[(name, day), "dup_rows"]) == fresh, f"dup rows={fresh}")
    check("no duplicates outside redteam (iteration log rounds 12 and 13)",
          int(dup.drop("redteam", level="source")["dup_rows"].sum()) == 0)

    # 7. Auth before and after cleaning.
    ba = csv("auth_before_after_by_day")
    raw_total, clean_total = val("SELECT count(*) FROM auth"), val("SELECT count(*) FROM clean")
    check("auth raw rows = 1,051,430,459 (iteration log round 12)", raw_total == 1_051_430_459 == int(ba["rows_raw"].sum()), f"{raw_total:,}")
    check("auth clean rows = 331,860,902 (iteration log round 12)", clean_total == 331_860_902 == int(ba["rows_clean"].sum()), f"{clean_total:,}")
    raw_lo, raw_gap = con.execute("SELECT count(*), count(*) FILTER (WHERE auth_type = '?' OR logon_type = '?') FROM auth WHERE auth_orient = 'LogOn'").fetchone()
    clean_lo, clean_gap = con.execute("SELECT count(*), count(*) FILTER (WHERE auth_type = '?' OR logon_type = '?') FROM clean WHERE auth_orient = 'LogOn'").fetchone()
    check("LogOn rows raw/clean = recount", (raw_lo, clean_lo) == (int(ba["logon_raw"].sum()), int(ba["logon_clean"].sum())), f"{raw_lo:,} / {clean_lo:,}")
    check("LogOn rows with a gap: 90,616 raw, 3 clean (iteration log round 12)",
          (raw_gap, clean_gap) == (90_616, 3) == (int(ba["logon_missing_raw"].sum()), int(ba["logon_missing_clean"].sum())), f"{raw_gap:,} / {clean_gap}")
    earlier = reports / "clean" / "auth_clean_by_day.csv"
    if earlier.exists():
        e = pd.read_csv(earlier).set_index("day")
        b = ba.set_index("day")
        same = all((e[a] == b[c]).all() for a, c in [("rows_raw", "rows_raw"), ("rows_04_dedupe", "rows_clean"), ("raw_logon", "logon_raw"),
                                                    ("clean_logon", "logon_clean"), ("raw_logon_missing", "logon_missing_raw"),
                                                    ("clean_logon_missing", "logon_missing_clean")])
        check("auth_before_after_by_day = reports/clean/auth_clean_by_day.csv (run of the clean layer)", same)
    else:
        print("INFO  reports/clean/auth_clean_by_day.csv not found, check skipped")
    at = csv("auth_type_before_after")
    check("auth_type_before_after has the N/A value (207,451,748 clean rows) and no missing label",
          at["auth_type"].notna().all() and int(at[at["auth_type"] == "N/A"]["rows_clean"].sum()) == val("SELECT count(*) FROM clean WHERE auth_type = 'N/A'"))
    check("auth_type_before_after sums to the row totals", (int(at["rows_raw"].sum()), int(at["rows_clean"].sum())) == (raw_total, clean_total))
    spell = at[at["auth_type"].str.startswith("MICROSOFT_")]
    check("MICROSOFT_AUTHENTICATION_PACKAGE_V1_0: 18 spellings raw, 1 clean (iteration log round 12)",
          (int((spell["rows_raw"] > 0).sum()), int((spell["rows_clean"] > 0).sum())) == (18, 1))
    fresh = val("SELECT count(DISTINCT auth_type) FILTER (WHERE auth_type LIKE 'MICROSOFT\\_%' ESCAPE '\\') FROM auth")
    check("distinct MICROSOFT_ spellings in raw = recount", fresh == 18, str(fresh))

    # 8. Machine IDs shared with auth. Recounted with an anti join instead of a left join.
    ids = csv("ids_in_auth").set_index("source")
    con.execute("CREATE TEMP TABLE auth_hosts AS SELECT DISTINCT h FROM (SELECT src_comp AS h FROM auth UNION ALL SELECT dst_comp FROM auth)")
    for name, query in [("redteam", "SELECT src_comp AS h FROM redteam UNION SELECT dst_comp FROM redteam"),
                        ("proc", "SELECT DISTINCT comp AS h FROM proc"),
                        ("dns", "SELECT src_comp AS h FROM dns UNION SELECT resolved_comp FROM dns"),
                        ("flows", "SELECT src_comp AS h FROM flows UNION SELECT dst_comp FROM flows")]:
        total, absent = con.execute(f"SELECT count(*), count(*) FILTER (WHERE h NOT IN (SELECT h FROM auth_hosts)) FROM ({query})").fetchone()
        check(f"ids_in_auth[{name}] = recount", (int(ids.loc[name, "hosts"]), int(ids.loc[name, "hosts_in_auth"])) == (total, total - absent),
              f"hosts={total:,} not in auth={absent}")

    # 9. Red team steps with a flow (days 1-15), written as EXISTS. Same definition as P3 of checks/lanl_probe.py: 7 of 663.
    steps, hits = con.execute("""
        SELECT count(*), count(*) FILTER (WHERE EXISTS (
            SELECT 1 FROM flows f WHERE f.day BETWEEN r.day - 1 AND r.day + 1 AND abs(f.time - r.time) <= 300
              AND ((f.src_comp = r.src_comp AND f.dst_comp = r.dst_comp) OR (f.src_comp = r.dst_comp AND f.dst_comp = r.src_comp))))
        FROM redteam r WHERE r.day BETWEEN 1 AND 15""").fetchone()
    m = csv("redteam_flow_match").iloc[0]
    check("redteam_flow_match = recount", (int(m["steps"]), int(m["steps_with_flow_5min"])) == (steps, hits), f"{hits}/{steps}")
    check("7 of 663 red team steps have a flow (checks/lanl_probe.py P3)", (steps, hits) == (663, 7))

    print(f"\n{'ALL CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
