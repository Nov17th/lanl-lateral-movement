#!/usr/bin/env python3
"""Check the clean layer of auth against raw auth, and check the four raw files that have no clean copy (read only).

    python pipeline/check_clean.py --out <LANL_OUT> [--memory-limit 8GB]

Prints PASS/FAIL per check and exits with 1 if any check fails. INFO lines are facts to record, not pass/fail.
Every check recomputes its number from raw with a separate query, not from the SQL steps in pipeline/clean/.
Heavy checks (duplicate rows) run one day at a time to keep memory low.
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "checks"))
from lanl_check import HUMAN_OK, NOISE_USER_SQL, SCHEMAS  # noqa: E402  same filter as the earlier reports

FULL_MSV = "MICROSOFT_AUTHENTICATION_PACKAGE_V1_0"
AUTH_TYPES = ("N/A", "?", "Kerberos", "NTLM", "Negotiate", FULL_MSV)
OTHER_FILES = ["flows", "dns", "proc", "redteam"]


def sql_path(path):
    return str(path).replace("\\", "/").replace("'", "''")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    out = Path(args.out)

    con = duckdb.connect()
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")
    for name, folder in [("raw", "auth"), ("clean", "clean/auth"), *[(f, f) for f in OTHER_FILES]]:
        glob = sql_path(out / folder / "day=*" / "*.parquet")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true)")

    failed = []

    def check(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        if not ok:
            failed.append(name)

    def val(query):
        return con.execute(query).fetchone()[0]

    def columns(table):
        return [(r[0], r[1]) for r in con.execute(f"DESCRIBE {table}").fetchall()]

    # 1. Same columns as raw.
    check("clean auth has the same columns and types as raw auth", columns("clean") == columns("raw"),
          ", ".join(c for c, _ in columns("clean")))

    # 2. Row counts: clean = raw rows that pass HUMAN_OK, per day and per event kind (no row lost or added).
    per_day = con.execute(f"""
        WITH r AS (SELECT day, count(*) AS n FROM raw WHERE {HUMAN_OK} GROUP BY day),
             c AS (SELECT day, count(*) AS n FROM clean GROUP BY day)
        SELECT count(*) FILTER (WHERE r.n IS DISTINCT FROM c.n), sum(r.n), sum(c.n), count(c.day)
        FROM r FULL JOIN c USING (day)""").fetchone()
    check("clean rows = raw rows passing HUMAN_OK, every day", per_day[0] == 0,
          f"days differing={per_day[0]}, raw human={per_day[1]:,}, clean={per_day[2]:,}, days={per_day[3]}")
    bad = val(f"""
        WITH r AS (SELECT auth_orient, count(*) AS n FROM raw WHERE {HUMAN_OK} GROUP BY 1),
             c AS (SELECT auth_orient, count(*) AS n FROM clean GROUP BY 1)
        SELECT count(*) FROM r FULL JOIN c USING (auth_orient) WHERE r.n IS DISTINCT FROM c.n""")
    check("clean rows per auth_orient = raw rows passing HUMAN_OK", bad == 0, f"kinds differing={bad}")
    fails = val(f"SELECT count(*) FROM raw WHERE outcome = 'Fail' AND NOT {NOISE_USER_SQL}")
    print(f"INFO  raw auth {val('SELECT count(*) FROM raw'):,} rows; failed events of human accounts "
          f"(not in clean, read them from raw): {fails:,}")

    # 3. Step 1 (filter): only successes of human accounts.
    check("clean outcome is Success only", val("SELECT count(*) FROM clean WHERE outcome <> 'Success'") == 0)
    n = val("SELECT count(*) FROM clean WHERE NOT regexp_full_match(src_user, 'U[0-9]+@.+')")
    check("clean src_user is a human account U<n>@<domain>", n == 0, f"other rows={n:,}")

    # 4. Step 2 (N/A): "?" only on LogOn, "N/A" only outside LogOn.
    for col in ["auth_type", "logon_type"]:
        n = val(f"SELECT count(*) FROM clean WHERE {col} = '?' AND auth_orient <> 'LogOn'")
        check(f"clean {col}: no '?' outside LogOn", n == 0, f"rows={n:,}")
        n = val(f"SELECT count(*) FROM clean WHERE {col} = 'N/A' AND auth_orient = 'LogOn'")
        check(f"clean {col}: no 'N/A' on LogOn", n == 0, f"rows={n:,}")
    n = val("SELECT count(*) FROM clean WHERE auth_orient = 'LogOn' AND (auth_type = '?' OR logon_type = '?')")
    print(f"INFO  clean LogOn rows still missing auth_type or logon_type ('?'): {n:,}")

    # 5. Step 3 (merge): one spelling of MSV1_0, no other unexpected auth_type.
    others = con.execute(f"SELECT auth_type, count(*) FROM clean WHERE auth_type NOT IN {AUTH_TYPES} "
                         "GROUP BY 1 ORDER BY 2 DESC LIMIT 10").fetchall()
    check("clean auth_type in N/A, ?, Kerberos, NTLM, Negotiate, MSV1_0 (no truncated spelling left)",
          not others, f"other values={others}")
    raw_msv = val(f"SELECT count(*) FROM raw WHERE {HUMAN_OK} AND auth_type LIKE 'MICROSOFT\\_%' ESCAPE '\\' "
                  f"AND substr('{FULL_MSV}', 1, length(auth_type)) = auth_type")
    clean_msv = val(f"SELECT count(*) FROM clean WHERE auth_type = '{FULL_MSV}'")
    check("clean MSV1_0 rows = raw human rows with any spelling of it", raw_msv == clean_msv, f"{clean_msv:,}")

    # 6. No NULL or empty value, and time agrees with day (auth and the four other files).
    for table in ["clean", *OTHER_FILES]:
        cols = columns(table)
        cond = " OR ".join([f'"{c}" IS NULL' for c, _ in cols] +
                           [f"\"{c}\" = ''" for c, t in cols if t == "VARCHAR"])
        check(f"no NULL or empty value in {table}", val(f"SELECT count(*) FROM {table} WHERE {cond}") == 0)
        n = val(f"SELECT count(*) FROM {table} WHERE day <> (time - 1) // 86400 + 1 OR day NOT BETWEEN 1 AND 58")
        check(f"{table}: day = (time - 1) // 86400 + 1, within 1..58", n == 0, f"rows={n:,}")

    # 7. "?" in the four files without a clean copy (the plan asks for this check).
    for table in OTHER_FILES:
        text_cols = [c for c, t in columns(table) if t == "VARCHAR"]
        n = val(f"SELECT count(*) FROM {table} WHERE " + " OR ".join(f'"{c}" = \'?\'' for c in text_cols))
        check(f"no '?' in {table} ({', '.join(text_cols)})", n == 0, f"rows={n:,}")
        expected = SCHEMAS[table] + ["day"]
        check(f"{table} has the columns of the converted file", [c for c, _ in columns(table)] == expected)

    # 8. Duplicate rows, one day at a time. Clean auth must have none; the other files are reported as found.
    def duplicates(table):
        days = [r[0] for r in con.execute(f"SELECT DISTINCT day FROM {table} ORDER BY 1").fetchall()]
        total = 0
        for d in days:
            total += val(f"SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM {table} WHERE day = {d})) "
                         f"FROM {table} WHERE day = {d}")
        return total, days

    n, days = duplicates("clean")
    check("no duplicate rows in clean auth (all columns)", n == 0, f"duplicates={n:,}, days={len(days)}")
    for table in OTHER_FILES:
        n, days = duplicates(table)
        print(f"INFO  {table}: {val(f'SELECT count(*) FROM {table}'):,} rows, {n:,} duplicate rows, "
              f"{len(days)} days: {days}")

    # 9. Red team link (information): do red team steps still find their LogOn row in clean auth?
    found = val("""SELECT count(*) FROM redteam r WHERE EXISTS (
                     SELECT 1 FROM clean a WHERE a.auth_orient = 'LogOn' AND a.time = r.time
                       AND a.src_user = r."user" AND a.src_comp = r.src_comp AND a.dst_comp = r.dst_comp)""")
    in_raw = val("""SELECT count(*) FROM redteam r WHERE EXISTS (
                     SELECT 1 FROM raw a WHERE a.time = r.time
                       AND a.src_user = r."user" AND a.src_comp = r.src_comp AND a.dst_comp = r.dst_comp)""")
    print(f"INFO  red team steps {val('SELECT count(*) FROM redteam')}: LogOn row in clean {found}, any row in raw {in_raw}")
    check("cleaning loses no red team step that raw auth has", found == in_raw, f"{found} vs {in_raw}")

    print(f"\n{'ALL CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
