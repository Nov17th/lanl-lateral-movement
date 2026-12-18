#!/usr/bin/env python3
"""Run TV4 b2 ANSI SQL feature pipeline on DuckDB using TV3 clean auth (+ raw auth for Fail).

Aligned with TV3's docs/data_dictionary.md:
  - Success remote LogOn features read from clean/auth (auto-detected under <out>/clean/auth or <out>/../clean/auth).
  - Failed remote LogOn counts read from raw <out>/auth (since clean/auth keeps Success only).
  - Also cross-checks totals against TV3's curated/edge_day when curated/ is present.

Usage:
    python analysis/run_features.py --out "$LANL_OUT" --source-mode clean
    python analysis/run_features.py --out "$LANL_OUT" --source-mode clean --rebuild
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import time

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.feature_spec import TOTAL_DAYS, validate_columns, validate_registry  # noqa: E402

SQL_DIR = Path(__file__).resolve().parent / "sql"


def sql_path(p: Path | str) -> str:
    return str(p).replace("\\", "/").replace("'", "''")


def resolve_layer_dir(out_dir: Path, layer_name: str, explicit_dir: str | None) -> Path | None:
    if explicit_dir:
        p = Path(explicit_dir)
        return p if p.is_dir() else None
    for cand in (out_dir / layer_name, out_dir.parent / layer_name):
        if cand.is_dir():
            return cand
    return None


def connect_duckdb(out_dir: Path, threads: int | None, memory_limit: str | None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order=false")
    if threads:
        con.execute(f"SET threads={int(threads)}")
    if memory_limit:
        con.execute(f"SET memory_limit='{memory_limit}'")
    tmp_dir = out_dir / ".duckdb_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{sql_path(tmp_dir)}'")
    return con


def run_pipeline(
    out_dir: Path,
    source_mode: str = "clean",
    clean_dir: str | None = None,
    curated_dir: str | None = None,
    max_days: int = TOTAL_DAYS,
    threads: int | None = None,
    memory_limit: str | None = None,
    rebuild: bool = False,
) -> tuple[Path, Path]:
    validate_registry()
    tv4_dir = out_dir / "tv4"
    tv4_dir.mkdir(parents=True, exist_ok=True)

    raw_auth_glob = sql_path(out_dir / "auth" / "day=*" / "*.parquet")
    resolved_clean = resolve_layer_dir(out_dir, "clean", clean_dir)
    resolved_curated = resolve_layer_dir(out_dir, "curated", curated_dir)

    if source_mode == "clean":
        if resolved_clean is None or not (resolved_clean / "auth").is_dir():
            sys.exit(f"Clean layer not found under {out_dir / 'clean'} or {out_dir.parent / 'clean'}. Pass --clean-dir or --source-mode raw.")
        success_glob = sql_path(resolved_clean / "auth" / "day=*" / "*.parquet")
    else:
        success_glob = raw_auth_glob

    print(f"[b2] Source mode: {source_mode}")
    print(f"[b2] Success auth glob: {success_glob}")
    print(f"[b2] Fail auth glob (raw): {raw_auth_glob}")

    con = connect_duckdb(out_dir, threads=threads, memory_limit=memory_limit)

    # 1. Create source views
    view_sql = (SQL_DIR / "00_views_source.sql").read_text(encoding="utf-8")
    view_sql = (
        view_sql.replace("{SUCCESS_AUTH_GLOB}", success_glob)
        .replace("{RAW_AUTH_GLOB}", raw_auth_glob)
        .replace("{MAX_DAY}", str(int(max_days)))
    )
    con.execute(view_sql)

    t0 = time.time()
    n_success, min_d, max_d = con.execute(
        "SELECT COUNT(*), MIN(day), MAX(day) FROM v_auth_success_remote"
    ).fetchone()
    n_fail = con.execute("SELECT COUNT(*) FROM v_auth_fail_remote").fetchone()[0]
    print(f"[b2] Source verified: success={n_success:,}, fail={n_fail:,}, days={min_d}..{max_d} ({time.time() - t0:.1f}s)")

    # Cross-check against TV3 curated/edge_day if present
    if resolved_curated and (resolved_curated / "edge_day").is_dir():
        cur_remote = con.execute(
            f"SELECT SUM(n_logon) FROM read_parquet('{sql_path(resolved_curated / 'edge_day' / 'day=*' / '*.parquet')}', hive_partitioning=true) "
            f"WHERE NOT is_local AND CAST(day AS INTEGER) <= {int(max_days)}"
        ).fetchone()[0]
        match_status = "EXACT MATCH" if cur_remote == n_success else f"DIFF ({n_success - cur_remote:+,})"
        print(f"[b2] Cross-check vs TV3 curated/edge_day (remote logons): {cur_remote:,} -> {match_status}")

    # 1b. Materialize hourly_edges in 5-day chunks
    t_he = time.time()
    he_dir = tv4_dir / "_hourly_edges"
    if rebuild and he_dir.is_dir():
        shutil.rmtree(he_dir)
    he_dir.mkdir(parents=True, exist_ok=True)
    he_template = (SQL_DIR / "01_hourly_edges.sql").read_text(encoding="utf-8").strip().rstrip(";")
    for d_lo in range(1, int(max_days) + 1, 5):
        d_hi = min(int(max_days), d_lo + 4)
        chunk_path = he_dir / f"days_{d_lo:02d}_{d_hi:02d}.parquet"
        if rebuild or not chunk_path.is_file():
            he_sql = he_template.replace("{DAY_LO}", str(d_lo)).replace("{DAY_HI}", str(d_hi))
            con.execute(f"COPY ({he_sql}) TO '{sql_path(chunk_path)}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute(f"CREATE OR REPLACE VIEW hourly_edges AS SELECT * FROM read_parquet('{sql_path(he_dir)}/*.parquet')")
    n_he = con.execute("SELECT COUNT(*) FROM hourly_edges").fetchone()[0]
    print(f"[b2] hourly_edges ready: {n_he:,} rows ({time.time() - t_he:.1f}s)")

    # 2. Materialize features_user_hour.parquet in 10-day chunks
    user_out = tv4_dir / "features_user_hour.parquet"
    user_chunks_dir = tv4_dir / "_user_chunks"
    if user_chunks_dir.is_dir():
        shutil.rmtree(user_chunks_dir)
    user_chunks_dir.mkdir(parents=True, exist_ok=True)
    user_template = (SQL_DIR / "02_user_hour_features.sql").read_text(encoding="utf-8").strip().rstrip(";")
    t1 = time.time()
    for d_lo in range(1, int(max_days) + 1, 10):
        d_hi = min(int(max_days), d_lo + 9)
        cp = user_chunks_dir / f"days_{d_lo:02d}_{d_hi:02d}.parquet"
        q = user_template.replace("{DAY_LO}", str(d_lo)).replace("{DAY_HI}", str(d_hi))
        con.execute(f"COPY ({q}) TO '{sql_path(cp)}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute(
        f"COPY (SELECT * FROM read_parquet('{sql_path(user_chunks_dir)}/*.parquet') ORDER BY day, hour_of_day, user_id) "
        f"TO '{sql_path(user_out)}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    t_user = time.time() - t1

    # 3. Materialize features_host_hour.parquet in 10-day chunks
    host_out = tv4_dir / "features_host_hour.parquet"
    host_chunks_dir = tv4_dir / "_host_chunks"
    if host_chunks_dir.is_dir():
        shutil.rmtree(host_chunks_dir)
    host_chunks_dir.mkdir(parents=True, exist_ok=True)
    host_template = (SQL_DIR / "03_host_hour_features.sql").read_text(encoding="utf-8").strip().rstrip(";")
    t2 = time.time()
    for d_lo in range(1, int(max_days) + 1, 10):
        d_hi = min(int(max_days), d_lo + 9)
        cp = host_chunks_dir / f"days_{d_lo:02d}_{d_hi:02d}.parquet"
        q = host_template.replace("{DAY_LO}", str(d_lo)).replace("{DAY_HI}", str(d_hi))
        con.execute(f"COPY ({q}) TO '{sql_path(cp)}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute(
        f"COPY (SELECT * FROM read_parquet('{sql_path(host_chunks_dir)}/*.parquet') ORDER BY day, hour_of_day, dst_comp) "
        f"TO '{sql_path(host_out)}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    t_host = time.time() - t2

    # 4. Validate schemas & print sanity checks
    for table_key, path, elapsed in (("user_hour", user_out, t_user), ("host_hour", host_out, t_host)):
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{sql_path(path)}')").fetchall()]
        missing = validate_columns(cols, table_key)
        if missing:
            raise AssertionError(f"Schema mismatch in {path.name}: missing columns {missing}")
        rows, d0, d1 = con.execute(
            f"SELECT COUNT(*), MIN(day), MAX(day) FROM read_parquet('{sql_path(path)}')"
        ).fetchone()
        size_mb = path.stat().st_size / (1024 * 1024)
        print(f"[b2] PASS {path.name}: {rows:,} rows, days {d0}..{d1}, {size_mb:.1f} MB ({elapsed:.1f}s)")

    # 5. Red team alignment check
    rt_dir = out_dir / "redteam"
    if rt_dir.is_dir():
        rt_glob = sql_path(rt_dir / "day=*" / "*.parquet")
        rt_uh_total, rt_uh_matched = con.execute(
            f"""
            WITH rt_uh AS (
                SELECT DISTINCT
                    "user" AS user_id,
                    CAST(day AS INTEGER) AS day,
                    CAST(FLOOR(((CAST(time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) AS hour_of_day
                FROM read_parquet('{rt_glob}', hive_partitioning = true)
                WHERE CAST(day AS INTEGER) <= {int(max_days)}
            )
            SELECT
                COUNT(*),
                SUM(CASE WHEN f.user_id IS NOT NULL THEN 1 ELSE 0 END)
            FROM rt_uh r
            LEFT JOIN read_parquet('{sql_path(user_out)}') f
                ON r.user_id = f.user_id AND r.day = f.day AND r.hour_of_day = f.hour_of_day
            """
        ).fetchone()
        print(f"[b2] Red team user-hour alignment: {rt_uh_matched}/{rt_uh_total} matched in features_user_hour.parquet")

    con.close()
    return user_out, host_out


def main() -> None:
    ap = argparse.ArgumentParser(description="Build TV4 b2 feature Parquet tables from TV3 clean auth (+ raw Fail).")
    ap.add_argument(
        "--out",
        default=os.environ.get("LANL_OUT"),
        required=os.environ.get("LANL_OUT") is None,
        help="LANL Parquet output directory (or set LANL_OUT env var)",
    )
    ap.add_argument("--source-mode", choices=["clean", "raw"], default="clean", help="Success auth source (default: clean)")
    ap.add_argument("--clean-dir", default=None, help="Optional explicit path to TV3 clean/ folder")
    ap.add_argument("--curated-dir", default=None, help="Optional explicit path to TV3 curated/ folder")
    ap.add_argument("--max-days", type=int, default=TOTAL_DAYS, help="Max days to process (default: 58)")
    ap.add_argument("--threads", type=int, default=4, help="DuckDB worker threads (default: 4)")
    ap.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit (default: 8GB)")
    ap.add_argument("--rebuild", action="store_true", help="Force rebuild of _hourly_edges cache")
    args = ap.parse_args()

    run_pipeline(
        out_dir=Path(args.out),
        source_mode=args.source_mode,
        clean_dir=args.clean_dir,
        curated_dir=args.curated_dir,
        max_days=args.max_days,
        threads=args.threads,
        memory_limit=args.memory_limit,
        rebuild=args.rebuild,
    )


if __name__ == "__main__":
    main()
