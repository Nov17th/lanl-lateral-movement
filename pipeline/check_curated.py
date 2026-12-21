#!/usr/bin/env python3
"""Check the curated layer against the clean layer and the raw flows (read only).

    python pipeline/check_curated.py --out <LANL_OUT> [--memory-limit 8GB] [--days 1-5] [--json [path]]

Prints PASS/FAIL/SKIP per check and exits with 1 if any check fails. Every check recomputes its number from the clean
or raw layer with a separate query, not from the SQL steps that built the table.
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

from pipeline.contract import ALLOWED_HOST_ROLES, CURATED_TABLES  # noqa: E402

DEFAULT_CHECKS_JSON = REPO_ROOT / "reports" / "curated" / "checks.json"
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


def _list_day_files(folder: Path, selected_days: list[int] | None = None) -> list[tuple[int, Path]]:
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
    """Run all curated-layer checks and return TV6-shaped check dicts (K01..K27)."""
    out = Path(out)
    cur_dir = out / "curated"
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

    all_edge_days = sorted({d for d, _ in _list_day_files(cur_dir / "edge_day", None)})
    is_subset = selected_days is not None and set(selected_days) != set(all_edge_days)
    subset_reason = "whole-period table covers days outside --days subset"

    con = duckdb.connect()
    try:
        con.execute(f"SET memory_limit='{memory_limit}'")
        con.execute(f"SET temp_directory='{sql_path(out / '.duckdb_tmp')}'")

        view_status: dict[str, tuple[bool, str]] = {}

        def make_view(name: str, sql: str) -> None:
            try:
                con.execute(f"CREATE OR REPLACE VIEW {name} AS {sql}")
                view_status[name] = (True, "")
            except duckdb.Error as exc:
                view_status[name] = (False, str(exc).splitlines()[0])

        def make_day_view(name: str, folder: Path, hive_partitioning: bool, empty_sql: str | None = None) -> None:
            files = [p for _, p in _list_day_files(folder, selected_days)]
            if not files:
                if empty_sql is not None:
                    make_view(name, empty_sql)
                else:
                    view_status[name] = (False, "no parquet files found")
                return
            make_view(name, f"SELECT * FROM {_read_parquet_list(files, hive_partitioning)}")

        def make_file_view(name: str, path: Path, day_filter: bool = False) -> None:
            if not path.is_file():
                view_status[name] = (False, f"missing {path.name}")
                return
            src = f"SELECT * FROM read_parquet('{sql_path(path)}')"
            if day_filter and selected_days is not None:
                day_list = ", ".join(str(d) for d in selected_days)
                src += f" WHERE day IN ({day_list})"
            make_view(name, src)

        empty_flows = (
            "SELECT 0::BIGINT AS time, 0::BIGINT AS duration, ''::VARCHAR AS src_comp, "
            "''::VARCHAR AS src_port, ''::VARCHAR AS dst_comp, ''::VARCHAR AS dst_port, "
            "0::INTEGER AS protocol, 0::BIGINT AS packets, 0::BIGINT AS bytes, 0::BIGINT AS day WHERE false"
        )
        make_day_view("auth", out / "clean" / "auth", hive_partitioning=False)
        make_day_view("flows", out / "flows", hive_partitioning=True, empty_sql=empty_flows)
        make_day_view("edge_day", cur_dir / "edge_day", hive_partitioning=False)
        make_day_view("host_day", cur_dir / "host_day", hive_partitioning=False)
        make_file_view("edge", cur_dir / "edge.parquet")
        make_file_view("dim_user", cur_dir / "dim_user.parquet")
        make_file_view("dim_host", cur_dir / "dim_host.parquet")
        make_file_view("flow_coverage", cur_dir / "flow_coverage.parquet", day_filter=True)

        rt_files = [p for _, p in _list_day_files(out / "redteam", None)]
        if rt_files:
            make_view("redteam", f"SELECT * FROM {_read_parquet_list(rt_files, hive_partitioning=True)}")
        else:
            view_status["redteam"] = (False, "no redteam files")

        def val(query: str) -> Any:
            return con.execute(query).fetchone()[0]

        def need(*names: str) -> str | None:
            for n in names:
                ok, err = view_status.get(n, (False, "view not loaded"))
                if not ok:
                    return f"{n}: {err}"
            return None

        def safe_check(cid: str, name: str, deps: tuple[str, ...], fn, expect: Any = "") -> None:
            missing = need(*deps)
            if missing:
                check(cid, name, False, missing, expect)
                return
            try:
                ok, value = fn()
                check(cid, name, ok, value, expect)
            except duckdb.Error as exc:
                check(cid, name, False, f"query error: {str(exc).splitlines()[0]}", expect)

        # K01-K06: Keys are unique.
        key_specs = [
            ("K01", "flow_coverage", "day"),
            ("K02", "edge_day", "day, src_user, src_comp, dst_comp"),
            ("K03", "host_day", "day, host"),
            ("K04", "edge", "src_user, src_comp, dst_comp"),
            ("K05", "dim_user", "src_user"),
            ("K06", "dim_host", "host"),
        ]
        for cid, table, key in key_specs:
            safe_check(
                cid,
                f"unique key {table}({key})",
                (table,),
                lambda table=table, key=key: (
                    (lambda r: (r[0] == r[1], f"rows={r[0]:,} distinct={r[1]:,}"))(
                        con.execute(f"SELECT count(*), count(DISTINCT ({key})) FROM {table}").fetchone()
                    )
                ),
                "rows = distinct",
            )

        # K07-K10: Totals match the clean layer.
        def _logon_count() -> int:
            return int(val("SELECT count(*) FROM auth WHERE auth_orient = 'LogOn'"))

        safe_check(
            "K07",
            "sum(edge_day.n_logon) = LogOn rows of clean auth",
            ("auth", "edge_day"),
            lambda: (
                (lambda a, e: (e == a, f"{e:,} vs {a:,}"))(
                    _logon_count(), int(val("SELECT coalesce(sum(n_logon), 0) FROM edge_day"))
                )
            ),
            "equal",
        )
        if is_subset:
            skip("K08", "sum(edge.n_logon) = LogOn rows of clean auth", subset_reason, "equal")
            skip("K09", "sum(dim_user.n_logon) = LogOn rows of clean auth", subset_reason, "equal")
            skip("K10", "sum(edge.n_ntlm) = NTLM LogOn rows of clean auth", subset_reason, "equal")
            skip("K11", "dim_user rows = distinct users with a LogOn", subset_reason, "equal")
            skip("K12", "dim_host rows = hosts in LogOn (src or dst) or flows (src)", subset_reason, "equal")
            skip("K13", "edge rows = distinct (user, src, dst) of LogOn", subset_reason, "equal")
        else:
            safe_check(
                "K08",
                "sum(edge.n_logon) = LogOn rows of clean auth",
                ("auth", "edge"),
                lambda: (
                    (lambda a, e: (e == a, f"{e:,} vs {a:,}"))(
                        _logon_count(), int(val("SELECT coalesce(sum(n_logon), 0) FROM edge"))
                    )
                ),
                "equal",
            )
            safe_check(
                "K09",
                "sum(dim_user.n_logon) = LogOn rows of clean auth",
                ("auth", "dim_user"),
                lambda: (
                    (lambda a, u: (u == a, f"{u:,} vs {a:,}"))(
                        _logon_count(), int(val("SELECT coalesce(sum(n_logon), 0) FROM dim_user"))
                    )
                ),
                "equal",
            )
            safe_check(
                "K10",
                "sum(edge.n_ntlm) = NTLM LogOn rows of clean auth",
                ("auth", "edge"),
                lambda: (
                    (lambda a, e: (e == a, f"{e:,} vs {a:,}"))(
                        int(val("SELECT count(*) FROM auth WHERE auth_orient = 'LogOn' AND auth_type = 'NTLM'")),
                        int(val("SELECT coalesce(sum(n_ntlm), 0) FROM edge")),
                    )
                ),
                "equal",
            )
            # K11-K13: Entities match the clean layer.
            safe_check(
                "K11",
                "dim_user rows = distinct users with a LogOn",
                ("auth", "dim_user"),
                lambda: (
                    (lambda u, d: (d == u, f"{d:,} vs {u:,}"))(
                        int(val("SELECT count(DISTINCT src_user) FROM auth WHERE auth_orient = 'LogOn'")),
                        int(val("SELECT count(*) FROM dim_user")),
                    )
                ),
                "equal",
            )
            safe_check(
                "K12",
                "dim_host rows = hosts in LogOn (src or dst) or flows (src)",
                ("auth", "flows", "dim_host"),
                lambda: (
                    (lambda h, d: (d == h, f"{d:,} vs {h:,}"))(
                        int(val(
                            "SELECT count(*) FROM (SELECT src_comp AS h FROM auth WHERE auth_orient = 'LogOn' "
                            "UNION SELECT dst_comp FROM auth WHERE auth_orient = 'LogOn' "
                            "UNION SELECT src_comp FROM flows)"
                        )),
                        int(val("SELECT count(*) FROM dim_host")),
                    )
                ),
                "equal",
            )
            safe_check(
                "K13",
                "edge rows = distinct (user, src, dst) of LogOn",
                ("auth", "edge"),
                lambda: (
                    (lambda p, e: (e == p, f"{e:,} vs {p:,}"))(
                        int(val(
                            "SELECT count(*) FROM (SELECT DISTINCT src_user, src_comp, dst_comp "
                            "FROM auth WHERE auth_orient = 'LogOn')"
                        )),
                        int(val("SELECT count(*) FROM edge")),
                    )
                ),
                "equal",
            )

        # K14-K15: fanout_smb_rpc recomputed from raw flows: every host with flows, every day.
        def _k14():
            bad = val("""
                WITH ref AS (
                    SELECT day, src_comp AS host, count(*) AS n_flows,
                           count(DISTINCT CASE WHEN dst_port IN ('135','139','445') THEN dst_comp END) AS fanout
                    FROM flows GROUP BY day, src_comp)
                SELECT count(*) FROM ref r LEFT JOIN host_day h USING (day, host)
                WHERE h.host IS NULL OR h.fanout_smb_rpc IS DISTINCT FROM r.fanout
                   OR h.n_flows_out IS DISTINCT FROM r.n_flows""")
            return bad == 0, f"mismatches={bad}"

        safe_check("K14", "host_day flow columns = raw flows (all days, all hosts)", ("flows", "host_day"), _k14, 0)
        safe_check(
            "K15",
            "sum(host_day.n_flows_out) = flows rows",
            ("flows", "host_day"),
            lambda: (
                (lambda tot, f: (tot == f, f"{tot:,} vs {f:,}"))(
                    int(val("SELECT coalesce(sum(n_flows_out), 0) FROM host_day")),
                    int(val("SELECT count(*) FROM flows")),
                )
            ),
            "equal",
        )

        # K16-K22: NULL rules.
        safe_check(
            "K16",
            "flow columns NULL iff flow_coverage = 'none'",
            ("host_day",),
            lambda: (
                (lambda n: (n == 0, f"rows={n:,}"))(
                    val(
                        "SELECT count(*) FROM host_day WHERE (flow_coverage = 'none') <> "
                        "(fanout_smb_rpc IS NULL AND n_flows_out IS NULL)"
                    )
                )
            ),
            0,
        )
        for cid, table in (
            ("K17", "edge_day"),
            ("K18", "edge"),
            ("K19", "dim_user"),
            ("K20", "dim_host"),
            ("K21", "flow_coverage"),
        ):
            def _no_null(table=table):
                cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
                n = val(f"SELECT count(*) FROM {table} WHERE " + " OR ".join(f'"{c}" IS NULL' for c in cols))
                return n == 0, f"rows with NULL={n}"

            safe_check(cid, f"no NULL in {table}", (table,), _no_null, 0)

        safe_check(
            "K22",
            "no NULL in host_day key and auth columns",
            ("host_day",),
            lambda: (
                (lambda n: (n == 0, f"rows={n:,}"))(
                    val(
                        "SELECT count(*) FROM host_day WHERE day IS NULL OR host IS NULL OR flow_coverage IS NULL "
                        "OR n_logon_out IS NULL OR n_logon_in IS NULL"
                    )
                )
            ),
            0,
        )

        # K23-K25: Internal consistency.
        safe_check(
            "K23",
            "edge: first_day <= last_day, n_days <= last-first+1, n_ntlm <= n_logon, n_logon >= n_days",
            ("edge",),
            lambda: (
                (lambda n: (n == 0, f"rows={n:,}"))(
                    val(
                        "SELECT count(*) FROM edge WHERE first_day > last_day "
                        "OR n_days > last_day - first_day + 1 OR n_ntlm > n_logon OR n_logon < n_days"
                    )
                )
            ),
            0,
        )
        safe_check(
            "K24",
            "edge.first_day = day of first_time",
            ("edge",),
            lambda: (
                (lambda n: (n == 0, f"rows={n:,}"))(
                    val("SELECT count(*) FROM edge WHERE (first_time - 1) // 86400 + 1 <> first_day")
                )
            ),
            0,
        )
        safe_check(
            "K25",
            "dim_host.role in (server, workstation, other)",
            ("dim_host",),
            lambda: (
                (lambda n: (n == 0, f"rows={n:,}"))(
                    val(f"SELECT count(*) FROM dim_host WHERE role NOT IN {ALLOWED_HOST_ROLES}")
                )
            ),
            0,
        )

        # K26: All 6 curated tables match the declared contract columns and DuckDB types.
        mismatches: list[str] = []
        for tname, contract in CURATED_TABLES.items():
            ok, err = view_status.get(tname, (False, "not loaded"))
            if not ok:
                mismatches.append(f"{tname} ({err})")
                continue
            try:
                actual = [(r[0], r[1]) for r in con.execute(f"DESCRIBE {tname}").fetchall()]
            except duckdb.Error as exc:
                mismatches.append(f"{tname} ({str(exc).splitlines()[0]})")
                continue
            expected = list(contract.columns)
            if actual != expected:
                mismatches.append(f"{tname}: got {actual}")
        check(
            "K26",
            "all 6 curated tables match contract columns and types",
            not mismatches,
            "6/6 match" if not mismatches else "; ".join(mismatches),
            "6/6 match",
        )

        # K27: is_local agrees with (src_comp = dst_comp) in edge and edge_day.
        safe_check(
            "K27",
            "edge and edge_day: is_local equals (src_comp = dst_comp)",
            ("edge", "edge_day"),
            lambda: (
                (lambda e, ed: (e == 0 and ed == 0, f"edge={e:,}, edge_day={ed:,}"))(
                    int(val("SELECT count(*) FROM edge WHERE is_local IS DISTINCT FROM (src_comp = dst_comp)")),
                    int(val("SELECT count(*) FROM edge_day WHERE is_local IS DISTINCT FROM (src_comp = dst_comp)")),
                )
            ),
            0,
        )

        # Red team link (information, not a pass/fail on the data).
        if view_status.get("redteam", (False, ""))[0] and view_status.get("edge", (False, ""))[0]:
            try:
                total, found, first, ntlm_edges = con.execute("""
                    SELECT count(*), count(e.src_user),
                           count(*) FILTER (WHERE e.first_time BETWEEN r.time - 5 AND r.time + 5),
                           count(*) FILTER (WHERE e.n_ntlm > 0)
                    FROM redteam r LEFT JOIN edge e
                      ON e.src_user = r."user" AND e.src_comp = r.src_comp AND e.dst_comp = r.dst_comp""").fetchone()
                info(
                    f"red team steps {total}: edge found {found}, edge first seen within 5 s of the step {first}, "
                    f"edge has NTLM logons {ntlm_edges}"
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
        help="write check results JSON (default path: reports/curated/checks.json)",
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
            checked_days = sorted({d for d, _ in _list_day_files(out / "curated" / "edge_day", None)})
        fp = _read_manifest_fingerprint(out, "curated")
        _write_checks_json(Path(args.json), "curated", checked_days, fp, results)

    failed = [r for r in results if r["status"] == "FAIL"]
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
