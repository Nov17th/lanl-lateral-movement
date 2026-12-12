#!/usr/bin/env python3
"""TV4 b5 helper: Export top false positives outside C17693 for dual manual review with TV3.

Enriches the top 50 non-redteam alerts (days 4..30, primary_src_comp != 'C17693') with:
  - dominant_logon_type from TV3's clean/auth (answers checklist Q2: Service/Batch?)
  - user_active_days, user_last_day, user_n_dst_hosts from TV3's curated/dim_user (Q3: regular schedule?)
  - dst_role, dst_n_users_in from TV3's curated/dim_host (Q4: shared server?)
  - Empty columns q1..q8, label, note matching docs/review_checklist.md.

Usage:
    python analysis/export_manual_review.py --out "$LANL_OUT" --top-n 50
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import duckdb
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.feature_spec import EVAL_DAYS  # noqa: E402


def resolve_layer(out_dir: Path, name: str, explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_dir() else None
    for cand in (out_dir / name, out_dir.parent / name):
        if cand.is_dir():
            return cand
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Export top non-C17693 false positives for TV4+TV3 manual review (b5).")
    ap.add_argument(
        "--out",
        default=os.environ.get("LANL_OUT"),
        required=os.environ.get("LANL_OUT") is None,
        help="LANL Parquet output directory (or set LANL_OUT env var)",
    )
    ap.add_argument("--clean-dir", default=None, help="Optional explicit path to TV3 clean/ folder")
    ap.add_argument("--curated-dir", default=None, help="Optional explicit path to TV3 curated/ folder")
    ap.add_argument("--top-n", type=int, default=50, help="Number of top false positives to export (default: 50)")
    args = ap.parse_args()

    out_dir = Path(args.out)
    tv4_dir = out_dir / "tv4"
    alerts_p = tv4_dir / "alerts_user_day.parquet"
    if not alerts_p.is_file():
        sys.exit(f"Missing {alerts_p}. Run analysis/score_anomalies.py first.")

    ud = pd.read_parquet(alerts_p)
    fp = ud[
        ud["day"].between(*EVAL_DAYS)  # is_eval_day also covers quiet days 31-58
        & (~ud["is_redteam"])
        & (ud["primary_src_comp"] != "C17693")
    ].sort_values("score_full", ascending=False).head(args.top_n).copy()

    fp.insert(
        0,
        "alert_id",
        fp.apply(lambda r: f"{r['user_id']}|d{int(r['day'])}|h{int(r['peak_hour'])}", axis=1),
    )

    con = duckdb.connect()
    curated_dir = resolve_layer(out_dir, "curated", args.curated_dir)
    if curated_dir:
        du_p = curated_dir / "dim_user.parquet"
        if du_p.is_file():
            du = con.execute(
                f"SELECT src_user AS user_id, n_active_days AS user_active_days, "
                f"last_day AS user_last_day, n_dst_hosts AS user_n_dst_hosts "
                f"FROM read_parquet('{str(du_p).replace(chr(92), '/')}')"
            ).df()
            fp = fp.merge(du, on="user_id", how="left")
        dh_p = curated_dir / "dim_host.parquet"
        if dh_p.is_file():
            dh = con.execute(
                f"SELECT host AS top_dst_comp, n_users_in AS dst_n_users_in "
                f"FROM read_parquet('{str(dh_p).replace(chr(92), '/')}')"
            ).df()
            fp = fp.merge(dh, on="top_dst_comp", how="left")

    clean_dir = resolve_layer(out_dir, "clean", args.clean_dir)
    if clean_dir and (clean_dir / "auth").is_dir():
        clean_glob = str(clean_dir / "auth" / "day=*" / "*.parquet").replace("\\", "/")
        con.register("fp_keys", fp[["user_id", "day", "peak_hour"]].drop_duplicates())
        lt = con.execute(
            f"""
            WITH matched AS (
                SELECT
                    a.src_user AS user_id,
                    CAST(a.day AS INTEGER) AS day,
                    CAST(FLOOR(((CAST(a.time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) AS peak_hour,
                    a.logon_type,
                    COUNT(*) AS cnt
                FROM read_parquet('{clean_glob}', hive_partitioning = true) a
                JOIN fp_keys k
                    ON a.src_user = k.user_id
                   AND CAST(a.day AS INTEGER) = k.day
                   AND CAST(FLOOR(((CAST(a.time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) = k.peak_hour
                WHERE a.auth_orient = 'LogOn' AND a.src_comp <> a.dst_comp
                GROUP BY 1, 2, 3, 4
            ),
            ranked AS (
                SELECT *, ROW_NUMBER() OVER (PARTITION BY user_id, day, peak_hour ORDER BY cnt DESC) AS rn
                FROM matched
            )
            SELECT user_id, day, peak_hour, logon_type AS dominant_logon_type
            FROM ranked WHERE rn = 1
            """
        ).df()
        fp = fp.merge(lt, on=["user_id", "day", "peak_hour"], how="left")
    con.close()

    # Add checklist columns per docs/review_checklist.md
    fp["reviewer"] = ""
    for q in range(1, 9):
        fp[f"q{q}"] = ""
    fp["label"] = ""
    fp["note"] = ""

    keep_cols = [
        "alert_id", "user_id", "day", "peak_hour", "primary_src_comp", "top_dst_comp",
        "dst_role", "dst_n_users_in", "dominant_logon_type",
        "user_active_days", "user_last_day", "user_n_dst_hosts",
        "src_fanout_smb_rpc", "src_fanout_rank_pct",
        "n_new_user_dst", "ntlm_ratio", "score_full", "score_no_ntlm", "reason_text",
        "reviewer", "q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8", "label", "note",
    ]
    keep_cols = [c for c in keep_cols if c in fp.columns]
    out_csv = tv4_dir / f"manual_review_top{args.top_n}.csv"
    fp[keep_cols].to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"[b5] Exported {len(fp)} top non-C17693 false positives to {out_csv}")
    if "dominant_logon_type" in fp.columns:
        print("[b5] Dominant logon_type breakdown in top false positives:")
        print(fp["dominant_logon_type"].value_counts(dropna=False).to_string())


if __name__ == "__main__":
    main()
