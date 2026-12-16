#!/usr/bin/env python3
"""Feature specification registry and D6 evidence verifier for TV4 (b1).

Single source of truth for feature schemas, ablation sets, hygiene constants,
and DataFrame validation shared across TV4 (b2, b3, b6) and TV6 (b3).

Usage:
    python analysis/feature_spec.py
    python analysis/feature_spec.py --out "$LANL_OUT"
    python analysis/feature_spec.py --json
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
from typing import Iterable

# Shared temporal and evaluation constants (aligned with checks/lanl_check.py)
DAY_SECONDS = 86_400
HOUR_SECONDS = 3_600
TOTAL_DAYS = 58
WARMUP_DAYS = 3
EVAL_DAYS = (4, 30)
QUIET_DAYS = (31, 58)
WORK_HOURS = (8, 17)  # inclusive relative working hours from D4 / report_full.md

# Shared SQL hygiene predicates (must stay aligned with checks/lanl_check.py)
NOISE_USER_SQL = (
    "(src_user LIKE '%$@%' OR src_user LIKE 'SYSTEM@%' OR src_user LIKE 'ANONYMOUS LOGON@%'"
    " OR src_user LIKE 'LOCAL SERVICE@%' OR src_user LIKE 'NETWORK SERVICE@%' OR src_user = '?')"
)
AUTH_TYPE_MSV1_PREFIX = "MICROSOFT_AUTHENTICA%"
AUTH_TYPE_MSV1_CANONICAL = "MICROSOFT_AUTHENTICATION_PACKAGE_V1_0"

VALID_ABLATION_TAGS = frozenset({"base", "ntlm", "offhours", "srchost"})

ABLATION_SETS: dict[str, frozenset[str]] = {
    "full": frozenset({"base", "ntlm", "offhours", "srchost"}),
    "no_ntlm": frozenset({"base", "offhours", "srchost"}),
    "no_offhours": frozenset({"base", "ntlm", "srchost"}),
    "no_srchost": frozenset({"base", "ntlm", "offhours"}),
}

FORBIDDEN_SCORING_COLS = frozenset(
    {"user_id", "src_user", "dst_user", "src_comp", "dst_comp", "primary_src_comp", "top_dst_comp", "sample_new_user"}
)


@dataclass(frozen=True)
class FeatureDef:
    name: str
    table: str
    dtype: str
    group: str
    ablation_tag: str
    question: str
    formula: str
    rationale: str


USER_HOUR_KEYS = ("user_id", "day", "hour_of_day", "hour_bin")
USER_HOUR_CONTEXT_COLS = ("primary_src_comp", "top_dst_comp")

HOST_HOUR_KEYS = ("dst_comp", "day", "hour_of_day", "hour_bin")
HOST_HOUR_CONTEXT_COLS = ("sample_new_user",)

USER_HOUR_FEATURES: tuple[FeatureDef, ...] = (
    FeatureDef(
        name="n_logon_success",
        table="user_hour",
        dtype="INTEGER",
        group="burst",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(*) on successful remote human LogOn",
        rationale="Captures sudden logon bursts including the 129/440 reused red team pairs",
    ),
    FeatureDef(
        name="n_dst_hosts",
        table="user_hour",
        dtype="INTEGER",
        group="burst",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(DISTINCT dst_comp)",
        rationale="Captures fan-out across multiple target hosts within one hour",
    ),
    FeatureDef(
        name="n_new_user_dst",
        table="user_hour",
        dtype="INTEGER",
        group="new_edge",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(DISTINCT dst_comp where hour_bin = first_seen(user_id, dst_comp))",
        rationale="Core D6 signal: 426.7x lift for red team vs normal human logons",
    ),
    FeatureDef(
        name="n_new_src_dst",
        table="user_hour",
        dtype="INTEGER",
        group="new_edge",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(DISTINCT (src_comp, dst_comp) first seen in hour_bin)",
        rationale="Captures novel host-to-host lateral paths",
    ),
    FeatureDef(
        name="n_new_user_src",
        table="user_hour",
        dtype="INTEGER",
        group="new_edge",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(DISTINCT src_comp where hour_bin = first_seen(user_id, src_comp))",
        rationale="Captures stolen credentials used from an unfamiliar source host",
    ),
    FeatureDef(
        name="max_dst_rarity",
        table="user_hour",
        dtype="DOUBLE",
        group="rarity",
        ablation_tag="base",
        question="Q2",
        formula="MAX(1.0 / (1.0 + prev_users_on_dst)) computed on days < day",
        rationale="M2 shows target-host rarity ranks red team new edges at median 6.0% without NTLM bias",
    ),
    FeatureDef(
        name="sum_new_dst_rarity",
        table="user_hour",
        dtype="DOUBLE",
        group="rarity",
        ablation_tag="base",
        question="Q2",
        formula="SUM(1.0 / (1.0 + prev_users_on_dst)) over new (user_id, dst_comp) edges",
        rationale="Amplifies accessing multiple rare hosts for the first time in one hour",
    ),
    FeatureDef(
        name="n_logon_fail",
        table="user_hour",
        dtype="INTEGER",
        group="failure",
        ablation_tag="base",
        question="Q2",
        formula="COUNT(*) on failed remote human LogOn",
        rationale="Auxiliary signal (low weight because LANL only logs failures for users with a success)",
    ),
    FeatureDef(
        name="fail_ratio",
        table="user_hour",
        dtype="DOUBLE",
        group="failure",
        ablation_tag="base",
        question="Q2",
        formula="n_logon_fail / (n_logon_success + n_logon_fail)",
        rationale="Normalizes failures relative to hourly logon volume",
    ),
    FeatureDef(
        name="network_logon_ratio",
        table="user_hour",
        dtype="DOUBLE",
        group="auth_type",
        ablation_tag="base",
        question="Q2",
        formula="AVG(logon_type = 'Network') on LogOn rows",
        rationale="Distinguishes network lateral logons from interactive/service logons (F1: LogOn only)",
    ),
    FeatureDef(
        name="ntlm_ratio",
        table="user_hour",
        dtype="DOUBLE",
        group="auth_type",
        ablation_tag="ntlm",
        question="Q2/Q6",
        formula="AVG(auth_type = 'NTLM') on LogOn rows",
        rationale="Strong indicator of Pass-the-Hash; isolated under 'ntlm' tag for D7 ablation",
    ),
    FeatureDef(
        name="n_ntlm_new_edges",
        table="user_hour",
        dtype="INTEGER",
        group="auth_type",
        ablation_tag="ntlm",
        question="Q2/Q6",
        formula="COUNT(DISTINCT dst_comp where new edge and auth_type = 'NTLM')",
        rationale="Combines new-edge and NTLM signals; excluded in no_ntlm configuration",
    ),
    FeatureDef(
        name="is_off_hours",
        table="user_hour",
        dtype="TINYINT",
        group="timing",
        ablation_tag="offhours",
        question="Q2/Q6",
        formula="1 if hour_of_day < 8 or hour_of_day >= 18 else 0",
        rationale="General SOC signal; isolated under 'offhours' tag to test Round 9 finding",
    ),
    FeatureDef(
        name="max_src_distinct_users",
        table="user_hour",
        dtype="INTEGER",
        group="source_host",
        ablation_tag="srchost",
        question="Q2/Q6",
        formula="MAX(distinct human users originating from src_comp on day, up to this hour)",
        rationale="Behavioural proxy for compromised jump hosts without using host ID; isolated under 'srchost'",
    ),
)

HOST_HOUR_FEATURES: tuple[FeatureDef, ...] = (
    FeatureDef(
        name="n_new_users_to_host",
        table="host_hour",
        dtype="INTEGER",
        group="unfamiliar_user",
        ablation_tag="base",
        question="Q3",
        formula="COUNT(DISTINCT user_id where hour_bin = first_seen(user_id, dst_comp))",
        rationale="Direct Q3 signal: unfamiliar accounts logging on to a target host",
    ),
    FeatureDef(
        name="new_user_ratio",
        table="host_hour",
        dtype="DOUBLE",
        group="unfamiliar_user",
        ablation_tag="base",
        question="Q3",
        formula="n_new_users_to_host / n_distinct_users_to_host",
        rationale="Separates shared servers with many regular users from hosts suddenly hit by strangers",
    ),
    FeatureDef(
        name="n_distinct_users_to_host",
        table="host_hour",
        dtype="INTEGER",
        group="host_volume",
        ablation_tag="base",
        question="Q3",
        formula="COUNT(DISTINCT user_id)",
        rationale="Hourly baseline of distinct accounts entering the host",
    ),
    FeatureDef(
        name="n_distinct_src_comps",
        table="host_hour",
        dtype="INTEGER",
        group="host_volume",
        ablation_tag="base",
        question="Q3",
        formula="COUNT(DISTINCT src_comp)",
        rationale="Tracks breadth of inbound source hosts",
    ),
    FeatureDef(
        name="prev_users_on_host",
        table="host_hour",
        dtype="INTEGER",
        group="host_rarity",
        ablation_tag="base",
        question="Q3",
        formula="Cumulative distinct human users on dst_comp on days < day",
        rationale="Causal host popularity: a new user on a 1-user workstation is far rarer than on a DC",
    ),
    FeatureDef(
        name="host_ntlm_ratio",
        table="host_hour",
        dtype="DOUBLE",
        group="auth_type",
        ablation_tag="ntlm",
        question="Q3/Q6",
        formula="AVG(auth_type = 'NTLM') on inbound LogOn rows",
        rationale="Inbound NTLM share; excluded in no_ntlm evaluation",
    ),
)

TABLES: dict[str, tuple[tuple[str, ...], tuple[FeatureDef, ...], tuple[str, ...]]] = {
    "user_hour": (USER_HOUR_KEYS, USER_HOUR_FEATURES, USER_HOUR_CONTEXT_COLS),
    "host_hour": (HOST_HOUR_KEYS, HOST_HOUR_FEATURES, HOST_HOUR_CONTEXT_COLS),
}


def get_feature_defs(table: str, ablation: str = "full") -> tuple[FeatureDef, ...]:
    """Return FeatureDef objects for a table and ablation configuration."""
    if table not in TABLES:
        raise ValueError(f"Unknown table '{table}'. Expected one of {sorted(TABLES)}.")
    if ablation not in ABLATION_SETS:
        raise ValueError(f"Unknown ablation '{ablation}'. Expected one of {sorted(ABLATION_SETS)}.")
    allowed_tags = ABLATION_SETS[ablation]
    _, features, _ = TABLES[table]
    return tuple(f for f in features if f.ablation_tag in allowed_tags)


def get_feature_names(table: str, ablation: str = "full") -> list[str]:
    """Return ordered list of scoring feature column names for a table and ablation."""
    return [f.name for f in get_feature_defs(table, ablation=ablation)]


def get_expected_columns(table: str) -> list[str]:
    """Return full ordered Parquet schema columns (keys + features + context)."""
    if table not in TABLES:
        raise ValueError(f"Unknown table '{table}'. Expected one of {sorted(TABLES)}.")
    keys, features, ctx = TABLES[table]
    return list(keys) + [f.name for f in features] + list(ctx)


def validate_registry() -> None:
    """Verify internal consistency of the feature specification."""
    for table, (keys, features, ctx) in TABLES.items():
        all_cols = list(keys) + [f.name for f in features] + list(ctx)
        if len(all_cols) != len(set(all_cols)):
            raise AssertionError(f"Duplicate column names found in {table}")
        for f in features:
            if f.ablation_tag not in VALID_ABLATION_TAGS:
                raise AssertionError(f"Invalid ablation_tag '{f.ablation_tag}' on {f.name}")
            if f.name in FORBIDDEN_SCORING_COLS:
                raise AssertionError(f"Forbidden ID/context column '{f.name}' in scoring features")


def validate_columns(columns: Iterable[str], table: str) -> list[str]:
    """Return list of missing expected columns (empty list means valid)."""
    present = set(columns)
    return [c for c in get_expected_columns(table) if c not in present]


def _extract_markdown_checks(report_path: Path, prefixes: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """Extract matching check rows from a markdown report table."""
    if not report_path.is_file():
        return []
    rows: list[tuple[str, str, str]] = []
    for line in report_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.strip("|").split("|")]
        if len(parts) >= 3 and parts[0].startswith(prefixes):
            rows.append((parts[0], parts[1], parts[2]))
    return rows


def load_evidence(repo_root: Path, out_dir: Path | None) -> dict[str, object]:
    """Read D6 and related check evidence from repo reports and optional --out/ml_check."""
    reports_dir = repo_root / "reports" / "data_check"
    evidence: dict[str, object] = {
        "reports_dir": str(reports_dir),
        "checks": [],
        "ml_check": {},
    }
    check_rows: list[dict[str, str]] = []
    sources = [
        ("report_full.md", ("D1", "D2", "D4", "D5", "D6", "D7")),
        ("report_probe.md", ("P1", "P2")),
        ("report_followup.md", ("F1", "F2")),
        ("report_proc.md", ("C6",)),
    ]
    for fname, prefixes in sources:
        for check, result, status in _extract_markdown_checks(reports_dir / fname, prefixes):
            check_rows.append({"source": fname, "check": check, "result": result, "status": status})
    evidence["checks"] = check_rows

    if out_dir is not None:
        ml_dir = out_dir / "ml_check"
        if ml_dir.is_dir():
            ml_summary: dict[str, object] = {}
            for name in ("prep.json", "m2.json", "m3.json"):
                fp = ml_dir / name
                if fp.is_file():
                    ml_summary[name] = json.loads(fp.read_text(encoding="utf-8"))
            evidence["ml_check"] = ml_summary
    return evidence


def _print_summary(evidence: dict[str, object]) -> None:
    print("=== TV4 b1: Verified Feature Specification ===")
    print(f"Eval window: days {EVAL_DAYS[0]}..{EVAL_DAYS[1]} (warm-up: 1..{WARMUP_DAYS}; quiet: {QUIET_DAYS[0]}..{QUIET_DAYS[1]})")
    print(f"Working hours (relative): {WORK_HOURS[0]}..{WORK_HOURS[1]}")
    print()

    checks = evidence.get("checks", [])
    if checks:
        print(f"Loaded {len(checks)} check rows from reports/data_check/:")
        for row in checks:
            if re.match(r"^(D6|D7|P1|C6)\b", row["check"]):
                print(f"  [{row['status']}] {row['check']}: {row['result']}")
        print()

    ml_check = evidence.get("ml_check", {})
    if ml_check:
        prep = ml_check.get("prep.json", {})
        m3 = ml_check.get("m3.json", {})
        if prep:
            funnel = prep.get("funnel", {})
            print(
                f"ml_check/prep.json: human_remote={funnel.get('human_remote', 'n/a'):,}, "
                f"rt_in_pair_daily={prep.get('rt_in_pair_daily', 'n/a')}/{prep.get('rt_events', 'n/a')}"
            )
        if m3:
            r1 = m3.get("rules", {}).get("R1", {})
            print(
                f"ml_check/m3.json floor R1 (new edge + NTLM): {r1.get('per_day', 'n/a')} alerts/day, "
                f"quiet={r1.get('per_day_quiet', 'n/a')}/day, caught={r1.get('caught', 'n/a')}/{r1.get('of', 'n/a')}"
            )
        print()

    for table in ("user_hour", "host_hour"):
        keys, features, ctx = TABLES[table]
        print(f"Table: features_{table} ({len(get_expected_columns(table))} cols: "
              f"{len(keys)} keys, {len(features)} scoring features, {len(ctx)} context cols)")
        for f in features:
            print(f"  - {f.name:<24} {f.dtype:<8} [{f.ablation_tag:<8}] {f.question:<5} | {f.formula}")
        print("  Ablation counts:", ", ".join(
            f"{ab}={len(get_feature_names(table, ab))}" for ab in ABLATION_SETS
        ))
        print()


def main() -> None:
    validate_registry()
    ap = argparse.ArgumentParser(description="Inspect and validate TV4 feature specification (b1).")
    ap.add_argument(
        "--out",
        default=os.environ.get("LANL_OUT"),
        help="Optional LANL Parquet/reports folder (defaults to LANL_OUT env var)",
    )
    ap.add_argument("--json", action="store_true", help="Print full specification as JSON")
    args = ap.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    out_dir = Path(args.out) if args.out else None
    evidence = load_evidence(repo_root, out_dir)

    if args.json:
        payload = {
            "constants": {
                "day_seconds": DAY_SECONDS,
                "hour_seconds": HOUR_SECONDS,
                "total_days": TOTAL_DAYS,
                "warmup_days": WARMUP_DAYS,
                "eval_days": list(EVAL_DAYS),
                "quiet_days": list(QUIET_DAYS),
                "work_hours": list(WORK_HOURS),
            },
            "ablation_sets": {k: sorted(v) for k, v in ABLATION_SETS.items()},
            "tables": {
                t: {
                    "keys": list(keys),
                    "features": [asdict(f) for f in feats],
                    "context": list(ctx),
                }
                for t, (keys, feats, ctx) in TABLES.items()
            },
            "evidence_count": len(evidence["checks"]),
        }
        print(json.dumps(payload, indent=2))
    else:
        _print_summary(evidence)


if __name__ == "__main__":
    main()
