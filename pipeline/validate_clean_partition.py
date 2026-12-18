"""Bounded-memory acceptance checks for one supplied TV3 clean auth partition."""
from pathlib import Path
import sys

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checks"))
from lanl_check import HUMAN_OK  # noqa: E402


def validate(clean_file, raw_root, day, expected, temp_root):
    def quoted(path):
        return "'" + str(path).replace("'", "''") + "'"

    raw_file = raw_root / "auth" / f"day={day}" / clean_file.name
    if not raw_file.is_file():
        raise ValueError(f"Missing corresponding raw partition: day {day}")
    with duckdb.connect() as con:
        con.execute("SET memory_limit='1GB'")
        con.execute("SET threads=2")
        con.execute("SET max_temp_directory_size='256MB'")
        con.execute(f"SET temp_directory={quoted(temp_root)}")
        con.execute(f"CREATE VIEW raw AS SELECT * FROM read_parquet({quoted(raw_file)}, hive_partitioning=true)")
        # TV3 stores day inside clean files. Read that column, not the folder label.
        con.execute(f"CREATE VIEW clean AS SELECT * FROM read_parquet({quoted(clean_file)}, hive_partitioning=false)")
        raw_schema = [(r[0], r[1]) for r in con.execute("DESCRIBE raw").fetchall()]
        clean_schema = [(r[0], r[1]) for r in con.execute("DESCRIBE clean").fetchall()]
        if clean_schema != raw_schema:
            raise ValueError(f"Schema differs from raw: day {day}")

        null_or_empty = " OR ".join(
            [f'"{c}" IS NULL' for c, _ in clean_schema]
            + [f'"{c}" = \'\'' for c, t in clean_schema if t == "VARCHAR"])
        values = con.execute(f"""SELECT
            count(*) AS rows,
            count(*) FILTER (WHERE {null_or_empty}) AS null_or_empty,
            count(*) FILTER (WHERE outcome <> 'Success' OR
                NOT regexp_full_match(src_user, 'U[0-9]+@.+')) AS invalid_human_success,
            count(*) FILTER (WHERE day <> {int(day)} OR time < 1 OR
                day <> (time-1)//86400+1) AS invalid_day,
            count(*) FILTER (WHERE auth_orient <> 'LogOn' AND
                (auth_type='?' OR logon_type='?')) AS invalid_missing_marker,
            count(*) FILTER (WHERE auth_orient='LogOn' AND
                (auth_type='N/A' OR logon_type='N/A')) AS invalid_na_marker,
            count(*) FILTER (WHERE auth_type NOT IN
                ('N/A','?','Kerberos','NTLM','Negotiate','MICROSOFT_AUTHENTICATION_PACKAGE_V1_0')) AS invalid_auth_type,
            count(*) FILTER (WHERE auth_orient='LogOn') AS logon_rows,
            count(*) FILTER (WHERE auth_orient='LogOn' AND
                (auth_type='?' OR logon_type='?')) AS logon_missing
            FROM clean""").fetchone()
        names = ["rows", "null_or_empty", "invalid_human_success", "invalid_day",
                 "invalid_missing_marker", "invalid_na_marker", "invalid_auth_type",
                 "logon_rows", "logon_missing"]
        result = dict(zip(names, values))
        for name in names[1:7]:
            if result[name]:
                raise ValueError(f"Clean day {day}: {name}={result[name]}")
        for name, column in [("rows", "rows_04_dedupe"), ("logon_rows", "clean_logon"),
                             ("logon_missing", "clean_logon_missing")]:
            if result[name] != int(expected[column]):
                raise ValueError(f"Clean day {day}: {name} differs from TV3's per-day report")
        raw_counts = dict(con.execute(f"SELECT auth_orient, count(*) FROM raw WHERE {HUMAN_OK} GROUP BY 1").fetchall())
        clean_counts = dict(con.execute("SELECT auth_orient, count(*) FROM clean GROUP BY 1").fetchall())
        if raw_counts != clean_counts or sum(raw_counts.values()) != result["rows"]:
            raise ValueError(f"Clean day {day}: event counts differ from raw human successes")
        result["raw_human_rows"] = sum(raw_counts.values())

        rt = raw_root / "redteam" / f"day={day}" / "data_0.parquet"
        result["redteam_in_raw"] = result["redteam_in_clean"] = 0
        if rt.is_file():
            con.execute(f"CREATE VIEW rt AS SELECT * FROM read_parquet({quoted(rt)}, hive_partitioning=true)")
            for table in ("raw", "clean"):
                condition = " AND a.auth_orient='LogOn'" if table == "clean" else ""
                result["redteam_in_" + table] = con.execute(f"""SELECT count(*) FROM rt r WHERE EXISTS (
                    SELECT 1 FROM {table} a WHERE a.time=r.time AND a.src_user=r."user"
                    AND a.src_comp=r.src_comp AND a.dst_comp=r.dst_comp {condition})""").fetchone()[0]
            if result["redteam_in_raw"] != result["redteam_in_clean"]:
                raise ValueError(f"Clean day {day}: red team match lost")
        return result
