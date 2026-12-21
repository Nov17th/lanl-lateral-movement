#!/usr/bin/env python3
"""Build reports/lineage/lineage.json from the declared lineage spec, manifests, checks, and TV6 metadata.

    python pipeline/build_lineage.py --out <LANL_OUT> [--output reports/lineage/lineage.json]

Every node receives one honest status:
  VERIFIED    verified by checks.json and matching manifest/upstream fingerprints
  STALE       manifest, files, SQL rules, or upstream fingerprint drifted
  FAILED      checks failed on the current files
  UNVERIFIED  required manifest or checks.json is missing
  UNKNOWN     downstream output records no TV3 input fingerprint (freshness cannot be proven)

Contains counts and statuses only; no LANL rows and no absolute local paths.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.lineage_spec import EDGES, LAYERS, NODE_BY_ID, NODES, LineageNode  # noqa: E402
from pipeline.verify_layer import verify  # noqa: E402

DEFAULT_OUTPUT = REPO_ROOT / "reports" / "lineage" / "lineage.json"

RAW_CHECK_IDS: dict[str, tuple[str, ...]] = {
    "raw.auth": ("C01", "C02", "C03"),
    "raw.flows": ("C16", "C17", "C18", "C19"),
    "raw.dns": ("C20", "C21", "C22", "C23"),
    "raw.proc": ("C24", "C25", "C26", "C27"),
    "raw.redteam": ("C28", "C29", "C30", "C31"),
}

UNKNOWN_REASONS: dict[str, str] = {
    "tv1.spread": "does not record TV3 clean/auth manifest fingerprint",
    "tv2.rhythm": "uses TV2's own inputs.json, not TV3's clean/_manifest.json fingerprint",
    "tv2.scaling": "uses TV2's own inputs.json, not TV3's clean/_manifest.json fingerprint",
    "tv3.quality": "reports/quality CSVs do not record TV3 clean/_manifest.json fingerprint",
    "tv4.alerts": "does not record TV3 clean/curated manifest fingerprints",
}


def _read_json(path: Path) -> dict[str, Any] | list[Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _raw_counts_from_quality(repo_root: Path) -> dict[str, tuple[int, int]]:
    """Return {source: (total_rows, days_with_data)} from reports/quality/rows_by_day.csv."""
    p = repo_root / "reports" / "quality" / "rows_by_day.csv"
    if not p.is_file():
        return {}
    totals: dict[str, int] = {}
    days: dict[str, int] = {}
    with open(p, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            src = row["source"]
            nrows = int(row["rows"])
            totals[src] = totals.get(src, 0) + nrows
            if nrows > 0:
                days[src] = days.get(src, 0) + 1
    return {src: (totals[src], days[src]) for src in totals}


def _checks_summary(checks_data: dict[str, Any] | list[Any] | None, ids: tuple[str, ...] | None = None) -> tuple[int | None, int | None, list[str]]:
    """Return (passed, total, failed_ids) for a checks.json payload, excluding INFO rows."""
    if checks_data is None:
        return None, None, []
    items = checks_data if isinstance(checks_data, list) else checks_data.get("checks", [])
    if ids is not None:
        wanted = set(ids)
        items = [c for c in items if c.get("id") in wanted]
    scored = [c for c in items if c.get("status") != "INFO"]
    total = len(scored)
    passed = sum(1 for c in scored if c.get("status") == "PASS")
    failed = [str(c.get("id")) for c in scored if c.get("status") == "FAIL"]
    return passed, total, failed


def _tv6_metadata(node: LineageNode, repo_root: Path) -> dict[str, Any]:
    out: dict[str, Any] = {
        "finished_utc": None,
        "code_commit": None,
        "checks_passed": None,
        "checks_total": None,
        "failed_checks": [],
    }
    if node.tv6_manifest:
        m = _read_json(repo_root / node.tv6_manifest)
        if isinstance(m, dict):
            out["finished_utc"] = m.get("finished_utc")
            out["code_commit"] = m.get("code_commit") or m.get("git_commit") or m.get("commit")
    if node.tv6_checks:
        c = _read_json(repo_root / node.tv6_checks)
        passed, total, failed = _checks_summary(c)
        out["checks_passed"] = passed
        out["checks_total"] = total
        out["failed_checks"] = failed
    return out


def _curated_table_reason(table_name: str, v_cur: dict[str, Any]) -> str:
    diffs = v_cur.get("diffs") or {}
    if table_name in (diffs.get("tables") or {}):
        matched = [r for r in v_cur.get("reasons", []) if f"table {table_name}:" in r]
        return "; ".join(matched) if matched else f"table {table_name} changed since manifest"
    if diffs.get("upstream_changed"):
        return "upstream clean layer fingerprint changed since curated manifest"
    if diffs.get("sql_changed"):
        return f"curated SQL rules changed: {diffs['sql_changed']}"
    if diffs.get("checks_manifest_mismatch") or diffs.get("checks_days_mismatch"):
        return "curated checks.json is stale relative to curated manifest"
    if diffs.get("failed_checks"):
        return f"curated checks failed: {diffs['failed_checks']}"
    if v_cur.get("reasons"):
        return "; ".join(v_cur["reasons"])
    return "verified against curated manifest and checks.json"


def _upstream_closure(node_id: str, parents: dict[str, list[str]]) -> list[str]:
    seen: set[str] = set()
    q = deque(parents.get(node_id, []))
    while q:
        cur = q.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        for p in parents.get(cur, []):
            if p not in seen:
                q.append(p)
    return sorted(seen)


def build_lineage(
    out: Path | str,
    *,
    repo_root: Path = REPO_ROOT,
    clean_checks_path: Path | str | None = None,
    curated_checks_path: Path | str | None = None,
) -> dict[str, Any]:
    """Assemble the lineage graph with honest per-node verification statuses."""
    out = Path(out)
    cc_path = Path(clean_checks_path) if clean_checks_path else repo_root / "reports" / "clean" / "checks.json"
    kc_path = Path(curated_checks_path) if curated_checks_path else repo_root / "reports" / "curated" / "checks.json"

    v_clean = verify(out, "clean", checks_path=cc_path, repo_root=repo_root)
    v_cur = verify(out, "curated", checks_path=kc_path, repo_root=repo_root)

    clean_manifest = _read_json(out / "clean" / "_manifest.json")
    cur_manifest = _read_json(out / "curated" / "_manifest.json")
    if not isinstance(clean_manifest, dict):
        clean_manifest = _read_json(repo_root / "reports" / "lineage" / "clean_manifest.json")
    if not isinstance(cur_manifest, dict):
        cur_manifest = _read_json(repo_root / "reports" / "lineage" / "curated_manifest.json")

    clean_checks = _read_json(cc_path)
    cur_checks = _read_json(kc_path)
    raw_counts = _raw_counts_from_quality(repo_root)

    cur_passed, cur_total, _ = _checks_summary(cur_checks)
    clean_passed, clean_total, _ = _checks_summary(clean_checks)

    # First pass: assign statuses for raw, clean, curated, analysis.
    node_records: dict[str, dict[str, Any]] = {}
    for node in NODES:
        if node.layer == "views":
            continue
        rec: dict[str, Any] = {
            "id": node.id,
            "label": node.label,
            "layer": node.layer,
            "owner": node.owner,
            "rel_path": node.rel_path,
            "builder": node.builder,
            "status": "UNKNOWN",
            "status_reason": "",
            "rows": None,
            "days": None,
            "checks_passed": None,
            "checks_total": None,
            "finished_utc": None,
            "code_commit": None,
            "manifest_fingerprint": None,
        }

        if node.layer == "raw":
            src_name = node.id.split(".", 1)[1]
            if src_name in raw_counts:
                rec["rows"], rec["days"] = raw_counts[src_name]
            ids = RAW_CHECK_IDS.get(node.id, ())
            passed, total, failed = _checks_summary(clean_checks, ids)
            rec["checks_passed"], rec["checks_total"] = passed, total
            if clean_checks is None:
                rec["status"] = "UNVERIFIED"
                rec["status_reason"] = "reports/clean/checks.json is missing"
            elif failed:
                rec["status"] = "FAILED"
                rec["status_reason"] = f"clean checks failed on raw {src_name}: {failed}"
            else:
                rec["status"] = "VERIFIED"
                rec["status_reason"] = f"all {total} read-only raw checks passed"

        elif node.id == "clean.auth":
            rec["status"] = v_clean["status"]
            rec["manifest_fingerprint"] = v_clean.get("manifest_fingerprint")
            rec["checks_passed"], rec["checks_total"] = clean_passed, clean_total
            if isinstance(clean_manifest, dict):
                tinfo = (clean_manifest.get("tables") or {}).get("auth") or {}
                rec["rows"] = tinfo.get("total_rows")
                rec["days"] = tinfo.get("n_days")
                rec["finished_utc"] = clean_manifest.get("created_utc")
                rec["code_commit"] = (clean_manifest.get("git") or {}).get("commit")
            if v_clean["status"] == "VERIFIED":
                rec["status_reason"] = "matches clean/_manifest.json and all clean checks passed"
            else:
                rec["status_reason"] = "; ".join(v_clean.get("reasons") or [])

        elif node.layer == "curated":
            tname = node.id.split(".", 1)[1]
            rec["status"] = v_cur["status"]
            rec["manifest_fingerprint"] = v_cur.get("manifest_fingerprint")
            rec["checks_passed"], rec["checks_total"] = cur_passed, cur_total
            if isinstance(cur_manifest, dict):
                tinfo = (cur_manifest.get("tables") or {}).get(tname) or {}
                rec["rows"] = tinfo.get("total_rows")
                rec["days"] = tinfo.get("n_days")
                rec["finished_utc"] = cur_manifest.get("created_utc")
                rec["code_commit"] = (cur_manifest.get("git") or {}).get("commit")
            rec["status_reason"] = _curated_table_reason(tname, v_cur)

        elif node.tv6_manifest is not None:
            meta = _tv6_metadata(node, repo_root)
            rec["finished_utc"] = meta["finished_utc"]
            rec["code_commit"] = meta["code_commit"]
            rec["checks_passed"] = meta["checks_passed"]
            rec["checks_total"] = meta["checks_total"]
            if meta["failed_checks"]:
                rec["status"] = "FAILED"
                rec["status_reason"] = f"TV6 checks failed: {meta['failed_checks']}"
            else:
                rec["status"] = "UNKNOWN"
                rec["status_reason"] = (
                    "TV6 manifest has no TV3 clean/curated manifest fingerprint "
                    f"(TV6 checks {meta['checks_passed']}/{meta['checks_total']} passed)"
                    if meta["checks_total"] is not None
                    else "TV6 manifest has no TV3 clean/curated manifest fingerprint"
                )

        else:
            rec["status"] = "UNKNOWN"
            rec["status_reason"] = UNKNOWN_REASONS.get(
                node.id, "does not record TV3 input manifest fingerprint"
            )

        node_records[node.id] = rec

    # Second pass: compute view statuses from direct + transitive upstream nodes.
    parents: dict[str, list[str]] = {}
    for edge in EDGES:
        parents.setdefault(edge.dst, []).append(edge.src)

    for node in NODES:
        if node.layer != "views":
            continue
        ancestors = _upstream_closure(node.id, parents)
        direct = sorted(parents.get(node.id, []))
        statuses = {a: node_records[a]["status"] for a in ancestors if a in node_records}
        failed_u = sorted(a for a, s in statuses.items() if s == "FAILED")
        stale_u = sorted(a for a, s in statuses.items() if s == "STALE")
        unknown_u = sorted(a for a, s in statuses.items() if s == "UNKNOWN")
        unver_u = sorted(a for a, s in statuses.items() if s == "UNVERIFIED")

        if failed_u:
            status = "FAILED"
            reason = f"upstream failed: {', '.join(failed_u)}"
        elif stale_u:
            status = "STALE"
            reason = f"upstream stale: {', '.join(stale_u)}"
        elif unknown_u:
            status = "UNKNOWN"
            reason = f"upstream lacks TV3 input fingerprint: {', '.join(unknown_u)}"
        elif unver_u:
            status = "UNVERIFIED"
            reason = f"upstream unverified: {', '.join(unver_u)}"
        else:
            status = "VERIFIED"
            reason = f"all {len(statuses)} upstream nodes verified (direct: {', '.join(direct)})"

        node_records[node.id] = {
            "id": node.id,
            "label": node.label,
            "layer": node.layer,
            "owner": node.owner,
            "rel_path": node.rel_path,
            "builder": node.builder,
            "status": status,
            "status_reason": reason,
            "rows": None,
            "days": None,
            "checks_passed": None,
            "checks_total": None,
            "finished_utc": None,
            "code_commit": None,
            "manifest_fingerprint": None,
        }

    ordered_nodes = [node_records[n.id] for n in NODES]
    counts = dict(sorted(Counter(r["status"] for r in ordered_nodes).items()))
    return {
        "schema_version": 1,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "layers": list(LAYERS),
        "status_counts": counts,
        "nodes": ordered_nodes,
        "edges": [{"src": e.src, "dst": e.dst} for e in EDGES],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), help="data folder (default: $LANL_OUT)")
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT), help="output lineage.json path")
    args = ap.parse_args()
    if not args.out:
        sys.exit("Set LANL_OUT or pass --out")

    lineage = build_lineage(args.out)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(lineage, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path.name} ({len(lineage['nodes'])} nodes, {len(lineage['edges'])} edges)")
    print("Status counts:", lineage["status_counts"])


if __name__ == "__main__":
    main()
