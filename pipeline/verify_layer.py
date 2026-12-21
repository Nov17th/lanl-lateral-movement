#!/usr/bin/env python3
"""Verify a clean or curated layer against its manifest and persisted checks.json.

    python pipeline/verify_layer.py --out <LANL_OUT> --layer {clean,curated,all}
        [--checks-json <path>] [--json]

Returns one of four statuses:
  VERIFIED    files, SQL rules, upstream fingerprint, and checks match and pass
  STALE       files, SQL rules, upstream fingerprint, or checks.json changed/mismatch
  FAILED      manifest matches live files, but at least one check failed
  UNVERIFIED  manifest or checks.json is missing or unreadable

Exit code is 0 if every verified layer is VERIFIED, else 1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.contract import LAYERS, rule_sql_files  # noqa: E402
from pipeline.layer_manifest import inspect_table, sha256_file  # noqa: E402


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _compare_table(
    name: str, expected: dict[str, Any] | None, live: dict[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    """Compare one table's live metadata against its manifest entry."""
    if expected is None:
        return {"missing_from_manifest": True}, [f"table {name}: missing from manifest"]
    if live.get("missing"):
        return {"missing": True}, [f"table {name}: missing on disk"]

    diff: dict[str, Any] = {}
    reasons: list[str] = []

    if live.get("schema_hash") != expected.get("schema_hash"):
        diff["schema_changed"] = True
        diff["expected_schema_hash"] = expected.get("schema_hash")
        diff["live_schema_hash"] = live.get("schema_hash")
        reasons.append(f"table {name}: schema changed")

    if expected.get("partitioned_by"):
        exp_rows = expected.get("rows_by_day") or {}
        live_rows = live.get("rows_by_day") or {}
        exp_days = {int(d) for d in exp_rows}
        live_days = {int(d) for d in live_rows}
        days_added = sorted(live_days - exp_days)
        days_removed = sorted(exp_days - live_days)

        exp_files = expected.get("files") or {}
        live_files = live.get("files") or {}
        changed_days: set[int] = set()
        row_deltas: dict[str, list[int]] = {}
        for day in sorted(exp_days & live_days):
            sday = str(day)
            if exp_rows[sday] != live_rows[sday]:
                changed_days.add(day)
                row_deltas[sday] = [int(exp_rows[sday]), int(live_rows[sday])]

        all_file_keys = set(exp_files) | set(live_files)
        for fkey in all_file_keys:
            ef = exp_files.get(fkey)
            lf = live_files.get(fkey)
            if ef == lf:
                continue
            day_val = (lf or ef or {}).get("day")
            if day_val is not None and int(day_val) in (exp_days & live_days):
                changed_days.add(int(day_val))

        days_changed = sorted(changed_days)
        if days_added:
            diff["days_added"] = days_added
            reasons.append(f"table {name}: days added {days_added}")
        if days_removed:
            diff["days_removed"] = days_removed
            reasons.append(f"table {name}: days removed {days_removed}")
        if days_changed:
            diff["days_changed"] = days_changed
            if row_deltas:
                diff["row_deltas"] = row_deltas
                delta_str = ", ".join(f"day {d}: {a} -> {b}" for d, (a, b) in row_deltas.items())
                reasons.append(f"table {name}: days changed {days_changed} (rows {delta_str})")
            else:
                reasons.append(f"table {name}: days changed {days_changed} (content changed, rows unchanged)")
    else:
        exp_files = expected.get("files") or {}
        live_files = live.get("files") or {}
        files_added = sorted(set(live_files) - set(exp_files))
        files_removed = sorted(set(exp_files) - set(live_files))
        files_changed = sorted(
            k for k in (set(exp_files) & set(live_files)) if exp_files[k] != live_files[k]
        )
        if files_added:
            diff["files_added"] = files_added
            reasons.append(f"table {name}: files added {files_added}")
        if files_removed:
            diff["files_removed"] = files_removed
            reasons.append(f"table {name}: files removed {files_removed}")
        if files_changed:
            diff["files_changed"] = files_changed
            if expected.get("total_rows") != live.get("total_rows"):
                reasons.append(
                    f"table {name}: files changed {files_changed} "
                    f"(rows {expected.get('total_rows')} -> {live.get('total_rows')})"
                )
            else:
                reasons.append(
                    f"table {name}: files changed {files_changed} (content changed, rows unchanged)"
                )

    return (diff or None), reasons


def verify(
    out: Path | str,
    layer: str,
    *,
    checks_path: Path | str | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Verify one layer ('clean' or 'curated') against its manifest and checks.json."""
    if layer not in LAYERS:
        raise ValueError(f"Unknown layer: {layer!r} (expected 'clean' or 'curated')")

    out = Path(out)
    manifest_path = out / layer / "_manifest.json"
    cpath = Path(checks_path) if checks_path is not None else repo_root / "reports" / layer / "checks.json"

    diffs: dict[str, Any] = {
        "missing_files": [],
        "sql_changed": [],
        "upstream_changed": False,
        "checks_manifest_mismatch": False,
        "checks_days_mismatch": False,
        "failed_checks": [],
        "tables": {},
    }
    reasons: list[str] = []

    manifest = _read_json(manifest_path)
    checks_data = _read_json(cpath)
    if manifest is None:
        diffs["missing_files"].append(f"{layer}/_manifest.json")
        reasons.append(f"missing or unreadable {layer}/_manifest.json")
    if checks_data is None:
        label = f"reports/{layer}/checks.json" if checks_path is None else cpath.name
        diffs["missing_files"].append(label)
        reasons.append(f"missing or unreadable checks file ({label})")

    if diffs["missing_files"]:
        return {
            "layer": layer,
            "status": "UNVERIFIED",
            "reasons": reasons,
            "diffs": diffs,
            "manifest_fingerprint": manifest.get("fingerprint") if manifest else None,
            "checks_manifest_fingerprint": checks_data.get("manifest_fingerprint") if checks_data else None,
        }

    assert manifest is not None and checks_data is not None

    # 1. Compare SQL rule file hashes.
    expected_sql: dict[str, str] = manifest.get("rules_sql") or {}
    live_sql = {
        p.relative_to(repo_root).as_posix(): sha256_file(p)
        for p in rule_sql_files(layer, repo_root)
    }
    sql_changed = sorted(
        k for k in (set(expected_sql) | set(live_sql)) if expected_sql.get(k) != live_sql.get(k)
    )
    if sql_changed:
        diffs["sql_changed"] = sql_changed
        reasons.append(f"SQL rules changed: {sql_changed}")

    # 2. Check live files per table against manifest.
    with duckdb.connect() as con:
        for tname, contract in LAYERS[layer].items():
            live_table = inspect_table(out, contract, con)
            tdiff, treas = _compare_table(tname, (manifest.get("tables") or {}).get(tname), live_table)
            if tdiff is not None:
                diffs["tables"][tname] = tdiff
                reasons.extend(treas)

        # 3. For curated, verify upstream clean manifest AND live clean files.
        if layer == "curated":
            recorded_fp = (manifest.get("upstream") or {}).get("clean_manifest_fingerprint")
            clean_manifest = _read_json(out / "clean" / "_manifest.json")
            if clean_manifest is None:
                diffs["upstream_changed"] = True
                reasons.append("upstream clean/_manifest.json is missing or unreadable")
            elif clean_manifest.get("fingerprint") != recorded_fp:
                diffs["upstream_changed"] = True
                reasons.append(
                    f"upstream clean manifest fingerprint changed "
                    f"({recorded_fp} -> {clean_manifest.get('fingerprint')})"
                )
            else:
                for ctname, ccontract in LAYERS["clean"].items():
                    clive = inspect_table(out, ccontract, con)
                    ctdiff, ctreas = _compare_table(
                        f"clean.{ctname}", (clean_manifest.get("tables") or {}).get(ctname), clive
                    )
                    if ctdiff is not None:
                        diffs["upstream_changed"] = True
                        reasons.extend(f"upstream {r}" for r in ctreas)

    # 4. Verify checks.json matches manifest fingerprint and day coverage.
    manifest_fp = manifest.get("fingerprint")
    checks_fp = checks_data.get("manifest_fingerprint")
    if checks_fp != manifest_fp:
        diffs["checks_manifest_mismatch"] = True
        reasons.append(
            f"checks.json manifest_fingerprint ({checks_fp}) does not match manifest ({manifest_fp})"
        )

    manifest_days: set[int] = set()
    for tinfo in (manifest.get("tables") or {}).values():
        if tinfo.get("partitioned_by") and tinfo.get("days"):
            manifest_days.update(int(d) for d in tinfo["days"])
    if manifest_days:
        raw_checks_days = checks_data.get("days")
        checks_days = {int(d) for d in raw_checks_days} if raw_checks_days is not None else set()
        missing_days = sorted(manifest_days - checks_days)
        if missing_days:
            diffs["checks_days_mismatch"] = True
            reasons.append(f"checks.json does not cover manifest days: {missing_days}")

    # 5. Collect failed checks.
    failed_checks = [
        str(c.get("id")) for c in (checks_data.get("checks") or []) if c.get("status") == "FAIL"
    ]
    if failed_checks:
        diffs["failed_checks"] = failed_checks
        reasons.append(f"checks failed: {failed_checks}")

    # 6. Determine overall status.
    is_stale = bool(
        diffs["sql_changed"]
        or diffs["upstream_changed"]
        or diffs["tables"]
        or diffs["checks_manifest_mismatch"]
        or diffs["checks_days_mismatch"]
    )
    if is_stale:
        status = "STALE"
    elif failed_checks:
        status = "FAILED"
    else:
        status = "VERIFIED"

    return {
        "layer": layer,
        "status": status,
        "reasons": reasons,
        "diffs": diffs,
        "manifest_fingerprint": manifest_fp,
        "checks_manifest_fingerprint": checks_fp,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--layer", choices=("clean", "curated", "all"), default="all", help="layer to verify")
    ap.add_argument("--checks-json", help="override checks.json path (single layer only)")
    ap.add_argument("--json", action="store_true", help="print result as JSON")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")
    if args.layer == "all" and args.checks_json:
        sys.exit("--checks-json cannot be used with --layer all")

    layers = ("clean", "curated") if args.layer == "all" else (args.layer,)
    results = [verify(args.out, layer, checks_path=args.checks_json) for layer in layers]

    if args.json:
        print(json.dumps(results[0] if len(results) == 1 else results, indent=2))
    else:
        for res in results:
            print(f"{res['layer']}: {res['status']}  (fingerprint={res['manifest_fingerprint']})")
            for reason in res["reasons"]:
                print(f"  - {reason}")

    sys.exit(0 if all(r["status"] == "VERIFIED" for r in results) else 1)


if __name__ == "__main__":
    main()
