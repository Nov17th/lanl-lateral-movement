#!/usr/bin/env python3
"""Test the clean and curated quality checks by injecting known faults into a day-2 sample.

    python pipeline/fault_injection.py --out <LANL_OUT> [--memory-limit 14GB] [--keep-faults]

Builds an untouched baseline sample under <out>/_faults/_baseline/ for day 2 (which has
red team steps) using the real pipeline runners, verifies that the control run passes
every check and reports VERIFIED, then injects one fault at a time into isolated copies.

Outputs (counts/statuses only, no LANL rows, no absolute paths):
  reports/quality/fault_matrix.csv
  reports/quality/fault_summary.md
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline import check_clean, check_curated  # noqa: E402
from pipeline.verify_layer import verify  # noqa: E402

SAMPLE_DAY = 2
DEFAULT_SEED = 42
DEFAULT_REPORTS_DIR = REPO_ROOT / "reports" / "quality"


def _q(path: Path | str) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


def _rewrite_parquet(path: Path, query_template: str) -> None:
    """Safely rewrite a single Parquet file via a temp file in the same directory."""
    tmp = path.with_suffix(".tmp.parquet")
    try:
        with duckdb.connect() as con:
            query = query_template.format(src=_q(path))
            con.execute(f"COPY ({query}) TO '{_q(tmp)}' (FORMAT parquet)")
        shutil.move(str(tmp), str(path))
    finally:
        if tmp.exists():
            tmp.unlink()


def _first_parquet(directory: Path) -> Path:
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix == ".parquet")
    if not files:
        raise FileNotFoundError(f"No parquet files found in {directory}")
    return files[0]


# ---------------------------------------------------------------------------
# 16 named fault functions (each stands for a realistic pipeline error)
# ---------------------------------------------------------------------------

def fault_duplicate_clean_rows(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate a double-load or broken deduplication step by duplicating 10 rows in clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    _rewrite_parquet(
        p,
        "SELECT * FROM read_parquet('{src}') UNION ALL (SELECT * FROM read_parquet('{src}') LIMIT 10)",
    )


def fault_question_outside_logon(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate skipping the N/A normalization rule by reverting '?' in auth_type on non-LogOn rows."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        ),
        targets AS (
            SELECT _rn FROM numbered WHERE auth_orient <> 'LogOn' ORDER BY _rn LIMIT 50
        )
        SELECT time, src_user, dst_user, src_comp, dst_comp,
               CASE WHEN _rn IN (SELECT _rn FROM targets) THEN '?' ELSE auth_type END AS auth_type,
               logon_type, auth_orient, outcome, day
        FROM numbered
        """,
    )


def fault_machine_account_row(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate a broken human-account filter leaking a machine account (C123$@DOM1) into clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    t_val = (day - 1) * 86400 + 100
    _rewrite_parquet(
        p,
        f"""
        SELECT * FROM read_parquet('{{src}}')
        UNION ALL
        SELECT {t_val}::BIGINT, 'C123$@DOM1', 'C123$@DOM1', 'C123', 'C2',
               'Kerberos', 'Network', 'LogOn', 'Success', {day}::BIGINT
        """,
    )


def fault_system_account_row(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate a broken human-account filter leaking a built-in SYSTEM account into clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    t_val = (day - 1) * 86400 + 110
    _rewrite_parquet(
        p,
        f"""
        SELECT * FROM read_parquet('{{src}}')
        UNION ALL
        SELECT {t_val}::BIGINT, 'SYSTEM@C1', 'SYSTEM@C1', 'C1', 'C1',
               'Kerberos', 'Service', 'LogOn', 'Success', {day}::BIGINT
        """,
    )


def fault_failure_row(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate omitting the outcome='Success' predicate so a failed human login enters clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    t_val = (day - 1) * 86400 + 120
    _rewrite_parquet(
        p,
        f"""
        SELECT * FROM read_parquet('{{src}}')
        UNION ALL
        SELECT {t_val}::BIGINT, 'U9999@DOM1', 'U9999@DOM1', 'C1', 'C2',
               'NTLM', 'Network', 'LogOn', 'Fail', {day}::BIGINT
        """,
    )


def fault_truncated_auth_type(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate regressing the MSV1_0 merge rule so a truncated spelling survives in clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        ),
        target AS (
            SELECT min(_rn) AS _tr FROM numbered WHERE auth_orient = 'LogOn'
        )
        SELECT time, src_user, dst_user, src_comp, dst_comp,
               CASE WHEN _rn = (SELECT _tr FROM target) THEN 'MICROSOFT_AUTHENTICATION_PACKA' ELSE auth_type END AS auth_type,
               logon_type, auth_orient, outcome, day
        FROM numbered
        """,
    )


def fault_missing_day_partition(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate an incomplete copy or failed job leaving a day partition missing from clean auth."""
    shutil.rmtree(out / "clean" / "auth" / f"day={day}")


def fault_renamed_column(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate an uncoordinated schema change renaming auth_orient to event_kind in clean auth."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    _rewrite_parquet(
        p,
        "SELECT * EXCLUDE (auth_orient), auth_orient AS event_kind FROM read_parquet('{src}')",
    )


def fault_changed_column_type(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate the round-15 DuckDB sum type bug by casting curated edge.n_logon from BIGINT to DOUBLE."""
    p = out / "curated" / "edge.parquet"
    _rewrite_parquet(
        p,
        """
        SELECT src_user, src_comp, dst_comp, is_local, first_time, first_day, last_day, n_days,
               CAST(n_logon AS DOUBLE) AS n_logon, n_ntlm
        FROM read_parquet('{src}')
        """,
    )


def fault_time_inconsistent_day(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate a partition/timezone bug where time shifts by +86400s without updating day."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        )
        SELECT CASE WHEN _rn <= 10 THEN time + 86400 ELSE time END AS time,
               src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome, day
        FROM numbered
        """,
    )


def fault_dropped_redteam_step(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate an overly aggressive filter accidentally dropping a real red team LogOn event."""
    rt_p = _first_parquet(out / "redteam" / f"day={day}")
    clean_p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    with duckdb.connect() as con:
        step = con.execute(
            f"""SELECT time, "user", src_comp, dst_comp
                FROM read_parquet('{_q(rt_p)}') ORDER BY time, "user", src_comp, dst_comp LIMIT 1"""
        ).fetchone()
    if step is None:
        raise ValueError(f"No redteam steps found for day {day}")
    t, u, s, d = step
    u_esc, s_esc, d_esc = u.replace("'", "''"), s.replace("'", "''"), d.replace("'", "''")
    _rewrite_parquet(
        clean_p,
        f"""
        SELECT * FROM read_parquet('{{src}}')
        WHERE NOT (auth_orient = 'LogOn' AND time = {int(t)}
                   AND src_user = '{u_esc}' AND src_comp = '{s_esc}' AND dst_comp = '{d_esc}')
        """,
    )


def fault_silent_delete_1pct(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate silent row loss (~1% of clean auth rows dropped deterministically using seed)."""
    p = _first_parquet(out / "clean" / "auth" / f"day={day}")
    with duckdb.connect() as con:
        total = int(con.execute(f"SELECT count(*) FROM read_parquet('{_q(p)}')").fetchone()[0])
    if total == 0:
        raise ValueError(f"No rows in clean auth day {day}")
    drop_n = max(1, round(total * 0.01))
    rng = random.Random(seed)
    drop_ids = sorted(rng.sample(range(1, total + 1), drop_n))
    id_sql = ", ".join(str(i) for i in drop_ids[:5000])
    if len(drop_ids) <= 5000:
        _rewrite_parquet(
            p,
            f"""
            WITH numbered AS (
                SELECT *, row_number() OVER () AS _rn FROM read_parquet('{{src}}')
            )
            SELECT * EXCLUDE (_rn) FROM numbered WHERE _rn NOT IN ({id_sql})
            """,
        )
    else:
        # Large sample: deterministic hash-based ~1% deletion seeded via offset.
        _rewrite_parquet(
            p,
            f"""
            WITH numbered AS (
                SELECT *, row_number() OVER () AS _rn FROM read_parquet('{{src}}')
            )
            SELECT * EXCLUDE (_rn) FROM numbered WHERE hash(_rn + {int(seed)}) % 100 <> 0
            """,
        )


def fault_edge_n_logon_off_by_one(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate an aggregation off-by-one bug adding 1 to n_logon on a single curated edge row."""
    p = out / "curated" / "edge.parquet"
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        )
        SELECT src_user, src_comp, dst_comp, is_local, first_time, first_day, last_day, n_days,
               CASE WHEN _rn = 1 THEN n_logon + 1 ELSE n_logon END AS n_logon,
               n_ntlm
        FROM numbered
        """,
    )


def fault_duplicate_edge_key(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate a broken GROUP BY or double append duplicating one row/key in curated edge."""
    p = out / "curated" / "edge.parquet"
    _rewrite_parquet(
        p,
        "SELECT * FROM read_parquet('{src}') UNION ALL (SELECT * FROM read_parquet('{src}') LIMIT 1)",
    )


def fault_post_manifest_tamper(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate in-place editing of curated/edge_day after manifests were written (same row count)."""
    p = _first_parquet(out / "curated" / "edge_day" / f"day={day}")
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        )
        SELECT day, src_user, src_comp, dst_comp, is_local, n_logon, n_ntlm,
               CASE WHEN _rn = 1 AND last_time = first_time THEN first_time + 1 ELSE first_time END AS first_time,
               CASE WHEN _rn = 1 THEN last_time + 1 ELSE last_time END AS last_time
        FROM numbered
        """,
    )


def fault_edge_is_local_flipped(out: Path, day: int = SAMPLE_DAY, seed: int = DEFAULT_SEED) -> None:
    """Simulate inverting is_local on one curated edge row, corrupting remote-logon filtering."""
    p = out / "curated" / "edge.parquet"
    _rewrite_parquet(
        p,
        """
        WITH numbered AS (
            SELECT *, row_number() OVER () AS _rn FROM read_parquet('{src}')
        )
        SELECT src_user, src_comp, dst_comp,
               CASE WHEN _rn = 1 THEN NOT is_local ELSE is_local END AS is_local,
               first_time, first_day, last_day, n_days, n_logon, n_ntlm
        FROM numbered
        """,
    )


@dataclass(frozen=True)
class FaultSpec:
    fault_id: str
    name: str
    layer: str
    fn: Callable[[Path, int, int], None]
    description: str
    needed_new_check: str = ""


FAULTS: tuple[FaultSpec, ...] = (
    FaultSpec("F01", "duplicate_clean_rows", "clean", fault_duplicate_clean_rows,
              "10 duplicate rows appended to clean/auth day=2"),
    FaultSpec("F02", "question_outside_logon", "clean", fault_question_outside_logon,
              "auth_type reverted to '?' on up to 50 non-LogOn rows"),
    FaultSpec("F03", "machine_account_row", "clean", fault_machine_account_row,
              "1 machine account row (C123$@DOM1) leaked into clean/auth"),
    FaultSpec("F04", "system_account_row", "clean", fault_system_account_row,
              "1 SYSTEM account row leaked into clean/auth"),
    FaultSpec("F05", "failure_row", "clean", fault_failure_row,
              "1 failed login (outcome='Fail') leaked into clean/auth"),
    FaultSpec("F06", "truncated_auth_type", "clean", fault_truncated_auth_type,
              "1 LogOn row with truncated MICROSOFT_AUTHENTICATION_PACKA"),
    FaultSpec("F07", "missing_day_partition", "clean", fault_missing_day_partition,
              "clean/auth/day=2 folder deleted"),
    FaultSpec("F08", "renamed_column", "clean", fault_renamed_column,
              "auth_orient renamed to event_kind in clean/auth"),
    FaultSpec("F09", "changed_column_type", "curated", fault_changed_column_type,
              "curated edge.n_logon cast from BIGINT to DOUBLE"),
    FaultSpec("F10", "time_inconsistent_day", "clean", fault_time_inconsistent_day,
              "10 rows have time shifted +86400s while day stays 2"),
    FaultSpec("F11", "dropped_redteam_step", "clean", fault_dropped_redteam_step,
              "1 red team LogOn step deleted from clean/auth"),
    FaultSpec("F12", "silent_delete_1pct", "clean", fault_silent_delete_1pct,
              "~1% of clean/auth rows silently deleted (seeded)"),
    FaultSpec("F13", "edge_n_logon_off_by_one", "curated", fault_edge_n_logon_off_by_one,
              "curated edge.n_logon incremented by 1 on 1 row"),
    FaultSpec("F14", "duplicate_edge_key", "curated", fault_duplicate_edge_key,
              "1 row duplicated in curated/edge.parquet"),
    FaultSpec("F15", "post_manifest_tamper", "curated", fault_post_manifest_tamper,
              "curated edge_day timestamp edited in place after manifest (same row count)"),
    FaultSpec("F16", "edge_is_local_flipped", "curated", fault_edge_is_local_flipped,
              "is_local inverted on 1 row of curated/edge.parquet", needed_new_check="K27"),
)


def build_baseline_sample(src_out: Path, baseline_dir: Path, day: int, memory_limit: str) -> None:
    """Build an isolated day-2 sample with real runners, manifests, and checks.json."""
    if baseline_dir.exists():
        shutil.rmtree(baseline_dir)
    baseline_dir.mkdir(parents=True, exist_ok=True)

    for source in ("auth", "flows", "redteam"):
        src_day = src_out / source / f"day={day}"
        if not src_day.is_dir():
            raise FileNotFoundError(f"Missing raw source partition: {src_day}")
        dst_day = baseline_dir / source / f"day={day}"
        dst_day.mkdir(parents=True, exist_ok=True)
        for pf in src_day.glob("*.parquet"):
            shutil.copy2(pf, dst_day / pf.name)

    py = sys.executable
    cmds = [
        [py, str(REPO_ROOT / "pipeline" / "run_clean_auth.py"),
         "--out", str(baseline_dir), "--days", str(day), "--memory-limit", memory_limit, "--no-lineage-copy"],
        [py, str(REPO_ROOT / "pipeline" / "run_curated.py"),
         "--out", str(baseline_dir), "--days", str(day), "--memory-limit", memory_limit, "--no-lineage-copy"],
        [py, str(REPO_ROOT / "pipeline" / "check_clean.py"),
         "--out", str(baseline_dir), "--days", str(day), "--memory-limit", memory_limit,
         "--json", str(baseline_dir / "clean_checks.json")],
        [py, str(REPO_ROOT / "pipeline" / "check_curated.py"),
         "--out", str(baseline_dir), "--days", str(day), "--memory-limit", memory_limit,
         "--json", str(baseline_dir / "curated_checks.json")],
    ]
    for cmd in cmds:
        subprocess.run(cmd, check=True)


def _prepare_fault_copy(baseline_dir: Path, fault_dir: Path, day: int) -> None:
    if fault_dir.exists():
        shutil.rmtree(fault_dir)
    fault_dir.mkdir(parents=True, exist_ok=True)
    for raw_src in ("auth", "flows", "redteam"):
        (fault_dir / raw_src).symlink_to((baseline_dir / raw_src).resolve())
    shutil.copytree(baseline_dir / "clean", fault_dir / "clean")
    shutil.copytree(baseline_dir / "curated", fault_dir / "curated")
    shutil.copy2(baseline_dir / "clean_checks.json", fault_dir / "clean_checks.json")
    shutil.copy2(baseline_dir / "curated_checks.json", fault_dir / "curated_checks.json")


def _status_to_cell(status: str) -> str:
    if status == "FAIL":
        return "caught"
    if status == "PASS":
        return "not caught"
    return "skip"


def run_suite(
    out: Path,
    memory_limit: str = "14GB",
    seed: int = DEFAULT_SEED,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
    keep_faults: bool = False,
    record_needed_new_check: bool = True,
) -> tuple[list[dict[str, str]], list[str]]:
    """Build baseline, verify control, inject all faults, and write matrix + summary."""
    faults_root = out / "_faults"
    baseline_dir = faults_root / "_baseline"
    print(f"Building day-{SAMPLE_DAY} baseline sample under {faults_root.name}/_baseline ...", flush=True)
    build_baseline_sample(out, baseline_dir, SAMPLE_DAY, memory_limit)

    # Control gate: untouched sample MUST pass every check and verify VERIFIED.
    ctrl_clean = check_clean.run_checks(baseline_dir, days=[SAMPLE_DAY], memory_limit=memory_limit, verbose=False)
    ctrl_cur = check_curated.run_checks(baseline_dir, days=[SAMPLE_DAY], memory_limit=memory_limit, verbose=False)
    ctrl_v_clean = verify(baseline_dir, "clean", checks_path=baseline_dir / "clean_checks.json")
    ctrl_v_cur = verify(baseline_dir, "curated", checks_path=baseline_dir / "curated_checks.json")

    ctrl_fails = [r["id"] for r in ctrl_clean + ctrl_cur if r["status"] == "FAIL"]
    if ctrl_fails or ctrl_v_clean["status"] != "VERIFIED" or ctrl_v_cur["status"] != "VERIFIED":
        raise RuntimeError(
            f"Control run failed! failed_checks={ctrl_fails}, "
            f"verify_clean={ctrl_v_clean['status']} ({ctrl_v_clean['reasons']}), "
            f"verify_curated={ctrl_v_cur['status']} ({ctrl_v_cur['reasons']})"
        )
    print(
        f"Control PASSED: {sum(r['status'] == 'PASS' for r in ctrl_clean)} clean PASS, "
        f"{sum(r['status'] == 'PASS' for r in ctrl_cur)} curated PASS, both VERIFIED.",
        flush=True,
    )

    check_ids = [r["id"] for r in ctrl_clean] + [r["id"] for r in ctrl_cur]
    rows: list[dict[str, str]] = []

    for spec in FAULTS:
        fault_dir = faults_root / spec.fault_id
        _prepare_fault_copy(baseline_dir, fault_dir, SAMPLE_DAY)
        spec.fn(fault_dir, SAMPLE_DAY, seed)

        c_res = check_clean.run_checks(fault_dir, days=[SAMPLE_DAY], memory_limit=memory_limit, verbose=False)
        k_res = check_curated.run_checks(fault_dir, days=[SAMPLE_DAY], memory_limit=memory_limit, verbose=False)
        v_clean = verify(fault_dir, "clean", checks_path=fault_dir / "clean_checks.json")["status"]
        v_cur = verify(fault_dir, "curated", checks_path=fault_dir / "curated_checks.json")["status"]

        row: dict[str, str] = {"fault_id": spec.fault_id, "fault": spec.name, "layer": spec.layer}
        caught_by: list[str] = []
        for r in c_res + k_res:
            cell = _status_to_cell(r["status"])
            row[r["id"]] = cell
            if cell == "caught":
                caught_by.append(r["id"])
        row["verify_clean"] = v_clean
        row["verify_curated"] = v_cur
        row["needed_new_check"] = spec.needed_new_check if record_needed_new_check else ""
        rows.append(row)

        print(
            f"  {spec.fault_id} {spec.name:<28} caught_by={caught_by or ['NONE']}  "
            f"verify=({v_clean}, {v_cur})",
            flush=True,
        )
        if not keep_faults:
            shutil.rmtree(fault_dir)

    if not keep_faults and faults_root.exists():
        shutil.rmtree(faults_root)

    reports_dir.mkdir(parents=True, exist_ok=True)
    fieldnames = ["fault_id", "fault", "layer", *check_ids, "verify_clean", "verify_curated", "needed_new_check"]
    matrix_path = reports_dir / "fault_matrix.csv"
    with open(matrix_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    summary_path = reports_dir / "fault_summary.md"
    summary_path.write_text(_build_summary_md(rows, check_ids, seed), encoding="utf-8")
    print(f"\nWrote {matrix_path.name} and {summary_path.name} to reports/quality/")
    return rows, check_ids


def _build_summary_md(rows: list[dict[str, str]], check_ids: list[str], seed: int) -> str:
    n_faults = len(rows)
    caught_by_checks = [
        r for r in rows if any(r[cid] == "caught" for cid in check_ids)
    ]
    caught_by_verify = [
        r for r in rows if r["verify_clean"] != "VERIFIED" or r["verify_curated"] != "VERIFIED"
    ]
    caught_anywhere = [
        r for r in rows
        if any(r[cid] == "caught" for cid in check_ids)
        or r["verify_clean"] != "VERIFIED"
        or r["verify_curated"] != "VERIFIED"
    ]
    missed_by_checks = [r for r in rows if not any(r[cid] == "caught" for cid in check_ids)]
    missed_anywhere = [
        r for r in rows
        if not any(r[cid] == "caught" for cid in check_ids)
        and r["verify_clean"] == "VERIFIED"
        and r["verify_curated"] == "VERIFIED"
    ]
    fired_counts = {cid: sum(1 for r in rows if r[cid] == "caught") for cid in check_ids}
    quiet_checks = [cid for cid in check_ids if fired_counts[cid] == 0]
    skipped_always = [cid for cid in check_ids if all(r[cid] == "skip" for r in rows)]

    lines = [
        "# Fault-injection summary",
        "",
        f"Tested on an isolated day-{SAMPLE_DAY} sample (with red team steps, seed `{seed}`), "
        "built with `pipeline/run_clean_auth.py` and `pipeline/run_curated.py`.",
        "Raw data was never modified; only temporary copies under `data/_faults/` were touched.",
        "",
        "## Overview",
        "",
        f"- **Faults injected:** {n_faults}",
        f"- **Caught by check runners (`check_clean` / `check_curated`):** {len(caught_by_checks)}/{n_faults}",
        f"- **Flagged by `verify_layer` (non-VERIFIED):** {len(caught_by_verify)}/{n_faults}",
        f"- **Caught by at least one check or `verify_layer`:** {len(caught_anywhere)}/{n_faults}",
        f"- **Missed by both checks and `verify_layer`:** {len(missed_anywhere)}/{n_faults}",
        "",
        "## Results per fault",
        "",
        "| ID | Fault | Layer | Checks that caught it | `verify_clean` | `verify_curated` | New check needed |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    spec_map = {s.fault_id: s for s in FAULTS}
    for r in rows:
        hit = [cid for cid in check_ids if r[cid] == "caught"]
        hit_str = ", ".join(hit) if hit else "none"
        new_c = r["needed_new_check"] or "–"
        lines.append(
            f"| {r['fault_id']} | `{r['fault']}` | {r['layer']} | {hit_str} | "
            f"{r['verify_clean']} | {r['verify_curated']} | {new_c} |"
        )

    lines.extend([
        "",
        "## Faults not caught by invariant checks",
        "",
    ])
    if missed_by_checks:
        for r in missed_by_checks:
            desc = spec_map[r["fault_id"]].description
            lines.append(
                f"- **{r['fault_id']} `{r['fault']}`**: {desc}. "
                f"Detected by `verify_layer` (`verify_clean={r['verify_clean']}`, "
                f"`verify_curated={r['verify_curated']}`) because the Parquet footer SHA-256 changed "
                "after the manifest was written even though row counts and timestamp invariants remained valid."
            )
    else:
        lines.append("- None.")

    lines.extend([
        "",
        "## Checks that did not fire on this suite",
        "",
        f"- **Always skipped on the day-{SAMPLE_DAY} sample (no `dns`/`proc` partitions copied):** "
        + (", ".join(skipped_always) if skipped_always else "none"),
        "- **Ran on day 2 but fired on 0 faults (not targeted by these 16 faults):** "
        + (", ".join(c for c in quiet_checks if c not in skipped_always) or "none"),
        "",
        "Quiet checks cover guards for other columns/tables (for example `logon_type`, `flows` integrity, "
        "`redteam` raw schema, `host_day` NULL rules, `dim_user`, and `dim_host`). They are kept unchanged.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--memory-limit", default="14GB")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--reports-dir", default=str(DEFAULT_REPORTS_DIR))
    ap.add_argument("--keep-faults", action="store_true", help="keep temporary copies under <out>/_faults/")
    ap.add_argument("--no-new-check-tag", action="store_true", help="leave needed_new_check blank (round-1 baseline)")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")

    run_suite(
        Path(args.out),
        memory_limit=args.memory_limit,
        seed=args.seed,
        reports_dir=Path(args.reports_dir),
        keep_faults=args.keep_faults,
        record_needed_new_check=not args.no_new_check_tag,
    )


if __name__ == "__main__":
    main()
