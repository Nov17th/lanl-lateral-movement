#!/usr/bin/env python3
"""Check the clean layer of auth against raw auth, and check the four raw files that have no clean copy (read only).

    python pipeline/check_clean.py --out <LANL_OUT> [--memory-limit 8GB] [--days 1-5] [--json [path]]

Prints PASS/FAIL/SKIP per check and exits with 1 if any check fails. INFO lines are facts to record, not pass/fail.
Every check recomputes its number from raw with a separate query, not from the SQL steps in pipeline/clean/.
Heavy checks (duplicate rows) run one day at a time to keep memory low.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "checks"))

from lanl_check import HUMAN_OK, NOISE_USER_SQL, SCHEMAS  # noqa: E402  same filter as the earlier reports
from pipeline.contract import ALLOWED_AUTH_TYPES, CLEAN_TABLES, FULL_MSV  # noqa: E402

OTHER_FILES = ["flows", "dns", "proc", "redteam"]
DEFAULT_CHECKS_JSON = REPO_ROOT / "reports" / "clean" / "checks.json"
_DAY_DIR_RE = re.compile(r"day=(\d+)")


def sql_path(path: Path | str) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


def parse_days_arg(days: str | Iterable[int] | None) -> list[int] | None:
    """Parse a day filter (None, '1-5,7', or iterable of ints) into a sorted list of unique ints."""
    if days is None:
        return None
    if isinstance(days, str):
        parsed: set[int] = set()
        for part in days.split(","):
            part = part.strip()
            if not part:
                continue
            a, _, b = part.partition("-")
            start, end = int(a), int(b or a)
            if start > end:
                raise ValueError(f"Invalid day range: {part!r}")
            parsed.update(range(start, end + 1))
        return sorted(parsed)
    return sorted({int(d) for d in days})


def _list_day_files(folder: Path, selected_days: list[int] | None) -> list[tuple[int, Path]]:
    """Return sorted (day, parquet_path) pairs under folder/day=N/*.parquet."""
    if not folder.is_dir():
        return []
    wanted = set(selected_days) if selected_days is not None else None
    found: list[tuple[int, Path]] = []
    for entry in folder.iterdir():
        if not entry.is_dir():
            continue
        m = _DAY_DIR_RE.fullmatch(entry.name)
        if not m:
            continue
        day = int(m.group(1))
        if wanted is not None and day not in wanted:
            continue
        for pf in sorted(entry.iterdir()):
            if pf.is_file() and pf.suffix == ".parquet":
                found.append((day, pf))
    found.sort(key=lambda pair: (pair[0], pair[1].name))
    return found


def _read_parquet_list(files: list[Path], hive_partitioning: bool) -> str:
    listed = ", ".join(f"'{sql_path(p)}'" for p in files)
    hive = "true" if hive_partitioning else "false"
    return f"read_parquet([{listed}], hive_partitioning={hive})"


def _create_source_view(
    con: duckdb.DuckDBPyConnection, name: str, files: list[Path], hive_partitioning: bool
) -> tuple[bool, str]:
    """Create a DuckDB view over explicit Parquet files; returns (ok, error_message)."""
    if not files:
        return False, "no parquet files found"
    try:
        con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM {_read_parquet_list(files, hive_partitioning)}")
        return True, ""
    except duckdb.Error as exc:
        return False, str(exc).splitlines()[0]


def _check_uniform_schema(
    con: duckdb.DuckDBPyConnection, files: list[tuple[int, Path]], hive_partitioning: bool
) -> tuple[list[tuple[str, str]] | None, str]:
    """Describe per-day Parquet schemas and detect inconsistencies across files."""
    if not files:
        return None, "no parquet files found"
    first_schema: list[tuple[str, str]] | None = None
    diffs: list[str] = []
    hive = "true" if hive_partitioning else "false"
    for day, pf in files:
        try:
            cols = [
                (r[0], r[1])
                for r in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet('{sql_path(pf)}', hive_partitioning={hive})"
                ).fetchall()
            ]
        except duckdb.Error as exc:
            return None, f"day={day}/{pf.name}: {str(exc).splitlines()[0]}"
        if first_schema is None:
            first_schema = cols
        elif cols != first_schema:
            diffs.append(f"day={day}/{pf.name}")
    if diffs:
        return first_schema, f"schema differs across files: {diffs[:5]}"
    return first_schema, ""


def _read_manifest_fingerprint(out: Path, layer: str) -> str | None:
    path = out / layer / "_manifest.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("fingerprint")
    except (OSError, json.JSONDecodeError):
        return None


def _write_checks_json(
    path: Path, layer: str, days: list[int], manifest_fingerprint: str | None, results: list[dict[str, Any]]
) -> None:
    summary = {
        "total": len(results),
        "pass": sum(1 for r in results if r["status"] == "PASS"),
        "fail": sum(1 for r in results if r["status"] == "FAIL"),
        "skip": sum(1 for r in results if r["status"] == "SKIP"),
    }
    payload = {
        "layer": layer,
        "checked_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": days,
        "manifest_fingerprint": manifest_fingerprint,
        "summary": summary,
        "checks": results,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def run_checks(
    out: Path | str,
    days: str | Iterable[int] | None = None,
    memory_limit: str = "8GB",
    *,
    verbose: bool = True,
) -> list[dict[str, Any]]:
    """Run all clean-layer checks and return TV6-shaped check dicts (C01..C31)."""
    out = Path(out)
    selected_days = parse_days_arg(days)
    results: list[dict[str, Any]] = []

    def record(cid: str, name: str, status: str, value: Any, expect: Any) -> None:
        results.append({"id": cid, "check": name, "status": status, "value": value, "expect": expect})
        if verbose:
            print(f"{status:<4}  {cid}  {name}  {value}")

    def check(cid: str, name: str, ok: bool, value: Any = "", expect: Any = "") -> None:
        record(cid, name, "PASS" if ok else "FAIL", value, expect)

    def skip(cid: str, name: str, reason: str, expect: Any = "") -> None:
        record(cid, name, "SKIP", reason, expect)

    def info(msg: str) -> None:
        if verbose:
            print(f"INFO  {msg}")

    con = duckdb.connect()
    try:
        con.execute(f"SET memory_limit='{memory_limit}'")
        con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")

        raw_files = _list_day_files(out / "auth", selected_days)
        clean_files = _list_day_files(out / "clean" / "auth", selected_days)
        other_files = {name: _list_day_files(out / name, selected_days) for name in OTHER_FILES}

        raw_ok, raw_err = _create_source_view(con, "raw", [p for _, p in raw_files], hive_partitioning=True)
        clean_schema, clean_schema_err = _check_uniform_schema(con, clean_files, hive_partitioning=False)
        clean_ok, clean_err = _create_source_view(con, "clean", [p for _, p in clean_files], hive_partitioning=False)
        other_ok: dict[str, tuple[bool, str]] = {}
        for name in OTHER_FILES:
            other_ok[name] = _create_source_view(
                con, name, [p for _, p in other_files[name]], hive_partitioning=True
            )

        def val(query: str) -> Any:
            return con.execute(query).fetchone()[0]

        def columns(table: str) -> list[tuple[str, str]]:
            return [(r[0], r[1]) for r in con.execute(f"DESCRIBE {table}").fetchall()]

        def safe_check(cid: str, name: str, fn, expect: Any = "") -> None:
            try:
                ok, value = fn()
                check(cid, name, ok, value, expect)
            except duckdb.Error as exc:
                check(cid, name, False, f"query error: {str(exc).splitlines()[0]}", expect)

        expected_clean_cols = list(CLEAN_TABLES["auth"].columns)

        # C01: Same columns and types as raw auth and the clean contract.
        if not raw_ok or not clean_ok or clean_schema_err:
            detail = "; ".join(x for x in (raw_err and f"raw: {raw_err}", clean_err and f"clean: {clean_err}", clean_schema_err) if x)
            check("C01", "clean auth has the same columns and types as raw auth", False, detail, expected_clean_cols)
        else:
            raw_cols = columns("raw")
            clean_cols = clean_schema or []
            ok = clean_cols == raw_cols and clean_cols == expected_clean_cols
            detail = ", ".join(c for c, _ in clean_cols) if ok else f"clean={clean_cols} raw={raw_cols}"
            check("C01", "clean auth has the same columns and types as raw auth", ok, detail, "matches raw and contract")

        # C02-C03: Row counts match raw rows passing HUMAN_OK, per day and per event kind.
        def _c02():
            if not raw_ok or not clean_ok:
                return False, f"missing raw/clean ({raw_err or clean_err})"
            per_day = con.execute(f"""
                WITH r AS (SELECT day, count(*) AS n FROM raw WHERE {HUMAN_OK} GROUP BY day),
                     c AS (SELECT day, count(*) AS n FROM clean GROUP BY day)
                SELECT count(*) FILTER (WHERE r.n IS DISTINCT FROM c.n),
                       coalesce(sum(r.n), 0), coalesce(sum(c.n), 0), count(c.day)
                FROM r FULL JOIN c USING (day)""").fetchone()
            return (
                per_day[0] == 0,
                f"days differing={per_day[0]}, raw human={per_day[1]:,}, clean={per_day[2]:,}, days={per_day[3]}",
            )

        safe_check("C02", "clean rows = raw rows passing HUMAN_OK, every day", _c02, "days differing=0")

        def _c03():
            if not raw_ok or not clean_ok:
                return False, f"missing raw/clean ({raw_err or clean_err})"
            bad = val(f"""
                WITH r AS (SELECT auth_orient, count(*) AS n FROM raw WHERE {HUMAN_OK} GROUP BY 1),
                     c AS (SELECT auth_orient, count(*) AS n FROM clean GROUP BY 1)
                SELECT count(*) FROM r FULL JOIN c USING (auth_orient) WHERE r.n IS DISTINCT FROM c.n""")
            return bad == 0, f"kinds differing={bad}"

        safe_check("C03", "clean rows per auth_orient = raw rows passing HUMAN_OK", _c03, "kinds differing=0")

        if raw_ok:
            try:
                fails = val(f"SELECT count(*) FROM raw WHERE outcome = 'Fail' AND NOT {NOISE_USER_SQL}")
                info(
                    f"raw auth {val('SELECT count(*) FROM raw'):,} rows; failed events of human accounts "
                    f"(not in clean, read them from raw): {fails:,}"
                )
            except duckdb.Error:
                pass

        # C04-C05: Step 1 (filter): only successes of human accounts.
        safe_check(
            "C04",
            "clean outcome is Success only",
            lambda: (
                (lambda n: (n == 0, f"other rows={n:,}"))(
                    val("SELECT count(*) FROM clean WHERE outcome <> 'Success'")
                )
                if clean_ok
                else (False, clean_err)
            ),
            0,
        )
        safe_check(
            "C05",
            "clean src_user is a human account U<n>@<domain>",
            lambda: (
                (lambda n: (n == 0, f"other rows={n:,}"))(
                    val("SELECT count(*) FROM clean WHERE NOT regexp_full_match(src_user, 'U[0-9]+@.+')")
                )
                if clean_ok
                else (False, clean_err)
            ),
            0,
        )

        # C06-C09: Step 2 (N/A): "?" only on LogOn, "N/A" only outside LogOn.
        for cid_q, cid_na, col in (("C06", "C07", "auth_type"), ("C08", "C09", "logon_type")):
            safe_check(
                cid_q,
                f"clean {col}: no '?' outside LogOn",
                lambda col=col: (
                    (lambda n: (n == 0, f"rows={n:,}"))(
                        val(f"SELECT count(*) FROM clean WHERE {col} = '?' AND auth_orient <> 'LogOn'")
                    )
                    if clean_ok
                    else (False, clean_err)
                ),
                0,
            )
            safe_check(
                cid_na,
                f"clean {col}: no 'N/A' on LogOn",
                lambda col=col: (
                    (lambda n: (n == 0, f"rows={n:,}"))(
                        val(f"SELECT count(*) FROM clean WHERE {col} = 'N/A' AND auth_orient = 'LogOn'")
                    )
                    if clean_ok
                    else (False, clean_err)
                ),
                0,
            )

        if clean_ok:
            try:
                n_miss = val(
                    "SELECT count(*) FROM clean WHERE auth_orient = 'LogOn' AND (auth_type = '?' OR logon_type = '?')"
                )
                info(f"clean LogOn rows still missing auth_type or logon_type ('?'): {n_miss:,}")
            except duckdb.Error:
                pass

        # C10-C11: Step 3 (merge): one spelling of MSV1_0, no other unexpected auth_type.
        def _c10():
            if not clean_ok:
                return False, clean_err
            others = con.execute(
                f"SELECT auth_type, count(*) FROM clean WHERE auth_type NOT IN {ALLOWED_AUTH_TYPES} "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
            ).fetchall()
            return not others, f"other values={others}"

        safe_check(
            "C10",
            "clean auth_type in N/A, ?, Kerberos, NTLM, Negotiate, MSV1_0 (no truncated spelling left)",
            _c10,
            "no other values",
        )

        def _c11():
            if not raw_ok or not clean_ok:
                return False, raw_err or clean_err
            raw_msv = val(
                f"SELECT count(*) FROM raw WHERE {HUMAN_OK} AND auth_type LIKE 'MICROSOFT\\_%' ESCAPE '\\' "
                f"AND substr('{FULL_MSV}', 1, length(auth_type)) = auth_type"
            )
            clean_msv = val(f"SELECT count(*) FROM clean WHERE auth_type = '{FULL_MSV}'")
            return raw_msv == clean_msv, f"{clean_msv:,} vs raw {raw_msv:,}"

        safe_check("C11", "clean MSV1_0 rows = raw human rows with any spelling of it", _c11, "equal")

        # C12-C13: No NULL or empty value, and time agrees with day in clean auth.
        def _no_null_or_empty(table: str):
            cols = columns(table)
            cond = " OR ".join(
                [f'"{c}" IS NULL' for c, _ in cols]
                + [f'"{c}" = \'\'' for c, t in cols if t == "VARCHAR"]
            )
            n = val(f"SELECT count(*) FROM {table} WHERE {cond}")
            return n == 0, f"rows={n:,}"

        def _time_matches_day(table: str):
            n = val(f"SELECT count(*) FROM {table} WHERE day <> (time - 1) // 86400 + 1 OR day NOT BETWEEN 1 AND 58")
            return n == 0, f"rows={n:,}"

        safe_check(
            "C12",
            "no NULL or empty value in clean",
            lambda: _no_null_or_empty("clean") if clean_ok else (False, clean_err),
            0,
        )
        safe_check(
            "C13",
            "clean: day = (time - 1) // 86400 + 1, within 1..58",
            lambda: _time_matches_day("clean") if clean_ok else (False, clean_err),
            0,
        )

        # C14: Duplicate rows in clean auth, checked one day at a time.
        def _duplicates(table: str) -> tuple[int, list[int]]:
            table_days = [r[0] for r in con.execute(f"SELECT DISTINCT day FROM {table} ORDER BY 1").fetchall()]
            total = 0
            for d in table_days:
                total += val(
                    f"SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM {table} WHERE day = {d})) "
                    f"FROM {table} WHERE day = {d}"
                )
            return total, table_days

        def _c14():
            if not clean_ok:
                return False, clean_err
            n, table_days = _duplicates("clean")
            return n == 0, f"duplicates={n:,}, days={len(table_days)}"

        safe_check("C14", "no duplicate rows in clean auth (all columns)", _c14, "duplicates=0")

        # C15: Red team link: cleaning loses no red team step that raw auth has.
        rt_ok, rt_err = other_ok["redteam"]
        if not other_files["redteam"]:
            skip("C15", "cleaning loses no red team step that raw auth has",
                 "no redteam partitions for selected days", "equal")
        else:
            def _c15():
                if not raw_ok or not clean_ok or not rt_ok:
                    return False, raw_err or clean_err or rt_err
                found = val("""SELECT count(*) FROM redteam r WHERE EXISTS (
                                 SELECT 1 FROM clean a WHERE a.auth_orient = 'LogOn' AND a.time = r.time
                                   AND a.src_user = r."user" AND a.src_comp = r.src_comp AND a.dst_comp = r.dst_comp)""")
                in_raw = val("""SELECT count(*) FROM redteam r WHERE EXISTS (
                                 SELECT 1 FROM raw a WHERE a.time = r.time
                                   AND a.src_user = r."user" AND a.src_comp = r.src_comp AND a.dst_comp = r.dst_comp)""")
                info(f"red team steps {val('SELECT count(*) FROM redteam')}: LogOn row in clean {found}, any row in raw {in_raw}")
                return found == in_raw, f"{found} vs {in_raw}"

            safe_check("C15", "cleaning loses no red team step that raw auth has", _c15, "equal")

        # C16-C31: Four raw files without a clean copy (flows, dns, proc, redteam).
        for idx, table in enumerate(OTHER_FILES):
            base = 16 + idx * 4
            c_null, c_day, c_q, c_cols = (f"C{base}", f"C{base + 1}", f"C{base + 2}", f"C{base + 3}")
            ok_flag, err_msg = other_ok[table]
            if not other_files[table]:
                reason = "no partitions for selected days"
                skip(c_null, f"no NULL or empty value in {table}", reason, 0)
                skip(c_day, f"{table}: day = (time - 1) // 86400 + 1, within 1..58", reason, 0)
                skip(c_q, f"no '?' in {table}", reason, 0)
                skip(c_cols, f"{table} has the columns of the converted file", reason, SCHEMAS[table] + ["day"])
                continue

            safe_check(
                c_null,
                f"no NULL or empty value in {table}",
                lambda table=table, ok_flag=ok_flag, err_msg=err_msg: (
                    _no_null_or_empty(table) if ok_flag else (False, err_msg)
                ),
                0,
            )
            safe_check(
                c_day,
                f"{table}: day = (time - 1) // 86400 + 1, within 1..58",
                lambda table=table, ok_flag=ok_flag, err_msg=err_msg: (
                    _time_matches_day(table) if ok_flag else (False, err_msg)
                ),
                0,
            )

            def _no_question_mark(table=table, ok_flag=ok_flag, err_msg=err_msg):
                if not ok_flag:
                    return False, err_msg
                text_cols = [c for c, t in columns(table) if t == "VARCHAR"]
                n = val(f"SELECT count(*) FROM {table} WHERE " + " OR ".join(f'"{c}" = \'?\'' for c in text_cols))
                return n == 0, f"rows={n:,}"

            text_label = ", ".join(c for c, t in columns(table) if t == "VARCHAR") if ok_flag else "text cols"
            safe_check(c_q, f"no '?' in {table} ({text_label})", _no_question_mark, 0)

            expected = SCHEMAS[table] + ["day"]
            safe_check(
                c_cols,
                f"{table} has the columns of the converted file",
                lambda table=table, ok_flag=ok_flag, err_msg=err_msg, expected=expected: (
                    (lambda actual: (actual == expected, actual))([c for c, _ in columns(table)])
                    if ok_flag
                    else (False, err_msg)
                ),
                expected,
            )

            if ok_flag:
                try:
                    n, table_days = _duplicates(table)
                    info(
                        f"{table}: {val(f'SELECT count(*) FROM {table}'):,} rows, {n:,} duplicate rows, "
                        f"{len(table_days)} days: {table_days}"
                    )
                except duckdb.Error:
                    pass
    finally:
        con.close()

    if verbose:
        failed = [r["id"] for r in results if r["status"] == "FAIL"]
        print(f"\n{'ALL CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)}")
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="8GB")
    ap.add_argument("--days", help="days to check, e.g. 2 or 1-5,7 (default: every day found)")
    ap.add_argument(
        "--json",
        nargs="?",
        const=str(DEFAULT_CHECKS_JSON),
        default=None,
        help="write check results JSON (default path: reports/clean/checks.json)",
    )
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")

    out = Path(args.out)
    selected_days = parse_days_arg(args.days)
    results = run_checks(out, days=selected_days, memory_limit=args.memory_limit, verbose=True)

    if args.json:
        if selected_days is not None:
            checked_days = selected_days
        else:
            checked_days = sorted({d for d, _ in _list_day_files(out / "clean" / "auth", None)})
        fp = _read_manifest_fingerprint(out, "clean")
        _write_checks_json(Path(args.json), "clean", checked_days, fp, results)

    failed = [r for r in results if r["status"] == "FAIL"]
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
