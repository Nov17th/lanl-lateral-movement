#!/usr/bin/env python3
"""TV4 b3: Causal 7-day rolling anomaly scoring with explainable reasons (Q2, Q3).

Scoring design (no clean baseline period in LANL):
  1. Strictly causal 7-day rolling window [d-7, d-1] per entity (never uses future days 31-58).
  2. Robust Z-score on log1p(x) using median/MAD with floor SIGMA_MIN=0.35 and cap 10.0.
  3. Peer rank S_peer: where this hour's signal falls among ALL entity-hours of the past 7 days
     (not the same day, which would need hours that have not happened yet). It still guards against
     an entity whose own baseline is already noisy (e.g. C17693).
  4. Warm-up flag is_eval_day = (day >= 4) excluding days 1-3 from Q6 evaluation.
  5. Streaming day-by-day window keeps peak RAM under ~500 MB on 6.38M user-hour rows.
  6. Outputs 4 user ablation scores + Q3 host scores + English reason_text + TV5 InvestigationContext fields.
  7. Hour tables keep hours with score >= alerting.MIN_SCORE (or a new edge), so the alert hour under any
     threshold can be found later (analysis/alerting.py).

Usage:
    python analysis/score_anomalies.py --out "$LANL_OUT"
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

import duckdb
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis.alerting import MIN_SCORE  # noqa: E402
from analysis.feature_spec import (  # noqa: E402
    DAY_SECONDS,
    HOUR_SECONDS,
    WARMUP_DAYS,
    validate_columns,
)

SIGMA_MIN = 0.35
Z_CAP = 10.0
ROLLING_DAYS = 7

USER_LOG_COLS = ("n_new_user_dst", "n_new_src_dst", "n_new_user_src", "n_dst_hosts", "n_logon_success")
HOST_LOG_COLS = ("n_new_users_to_host", "n_distinct_users_to_host", "n_distinct_src_comps")


def _score_single_day_robust_z(
    cur: pd.DataFrame,
    hist_frames: list[pd.DataFrame],
    entity_col: str,
    log_cols: tuple[str, ...],
    peer_signal_col: str,
) -> pd.DataFrame:
    """Compute causal 7-day rolling median/MAD robust z-scores and the past-7-day peer rank for one day."""
    log_names = [f"_log_{c}" for c in log_cols]
    out = cur.copy()

    if hist_frames:
        hist = pd.concat(hist_frames, ignore_index=True)
        grp = hist.groupby(entity_col, sort=False)
        med = grp[log_names].median()
        med_aligned = hist[[entity_col]].join(med, on=entity_col)
        abs_dev = pd.DataFrame({entity_col: hist[entity_col].values})
        for lc in log_names:
            abs_dev[lc] = np.abs(hist[lc].values - med_aligned[lc].values)
        mad = abs_dev.groupby(entity_col, sort=False)[log_names].median()

        out = out.join(med.add_suffix("_med"), on=entity_col)
        out = out.join(mad.add_suffix("_mad"), on=entity_col)
    else:
        for lc in log_names:
            out[f"{lc}_med"] = np.float32(0.0)
            out[f"{lc}_mad"] = np.float32(0.0)

    for c, lc in zip(log_cols, log_names):
        m = out[f"{lc}_med"].fillna(0.0).to_numpy(dtype=np.float32)
        s = np.maximum(np.float32(1.4826) * out[f"{lc}_mad"].fillna(0.0).to_numpy(dtype=np.float32), np.float32(SIGMA_MIN))
        out[f"z_{c}"] = np.clip((out[lc].to_numpy(dtype=np.float32) - m) / s, 0.0, Z_CAP)
        if c == log_cols[0]:
            out["_base_med_raw"] = np.expm1(m)

    # Peer rank against every entity-hour of [d-7, d-1]: share of past hours with a strictly lower signal.
    # No history (day 1) -> 0. Zero signal always -> 0.
    sig = out[peer_signal_col].to_numpy(dtype=np.float64)
    if hist_frames:
        ref = np.sort(hist[peer_signal_col].to_numpy(dtype=np.float64))
        pct = np.searchsorted(ref, sig, side="left") / ref.size
    else:
        pct = np.zeros_like(sig)
    s_peer = np.where(sig > 0.0, -np.log10(np.maximum(1.0 - pct, 1e-4)), 0.0)
    out["peer_pct"] = np.where(sig > 0.0, pct, 0.0).astype(np.float32)
    out["s_peer"] = np.clip(s_peer, 0.0, 4.0).astype(np.float32)

    drop_tmp = log_names + [f"{lc}_med" for lc in log_names] + [f"{lc}_mad" for lc in log_names]
    return out.drop(columns=drop_tmp)


def _build_user_reason(row: pd.Series) -> str:
    reasons: list[str] = []
    n_new = int(row["n_new_user_dst"])
    med_raw = float(row["_base_med_raw"])
    if n_new >= 2:
        reasons.append(f"First logon to {n_new} hosts in 1 hour (7-day median: {med_raw:.1f})")
    elif n_new == 1:
        reasons.append(f"First logon to host {row['top_dst_comp']}")

    if float(row["max_dst_rarity"]) >= 0.20 and n_new >= 1:
        reasons.append(f"Rare target host {row['top_dst_comp']}")

    if float(row["peer_pct"]) >= 0.99:
        top_pct = max(0.05, (1.0 - float(row["peer_pct"])) * 100.0)
        reasons.append(f"Top {top_pct:.1f}% most unusual in the network over the past 7 days")

    if int(row["n_new_user_src"]) >= 1 and len(reasons) < 3:
        reasons.append(f"Logon from new source host {row['primary_src_comp']}")

    if float(row["ntlm_ratio"]) >= 0.8 and int(row["n_ntlm_new_edges"]) >= 1 and len(reasons) < 3:
        reasons.append("NTLM on a new edge")

    if int(row["is_off_hours"]) == 1 and len(reasons) < 3:
        reasons.append("Off-hours activity (before 08:00 or after 18:00)")

    if not reasons:
        reasons.append(
            f"Burst of {int(row['n_logon_success'])} logons to {int(row['n_dst_hosts'])} hosts in 1 hour"
        )
    return "; ".join(reasons[:3])


def _build_host_reason(row: pd.Series) -> str:
    reasons: list[str] = []
    n_new = int(row["n_new_users_to_host"])
    prev_u = int(row["prev_users_on_host"])
    ratio = float(row["new_user_ratio"]) * 100.0
    if n_new >= 1:
        reasons.append(
            f"Host {row['dst_comp']} ({prev_u} past users) got {n_new} new accounts ({ratio:.0f}% of this hour's users)"
        )
    if pd.notna(row["sample_new_user"]) and str(row["sample_new_user"]).strip():
        reasons.append(f"Example new account: {row['sample_new_user']}")
    if float(row["peer_pct"]) >= 0.99:
        top_pct = max(0.05, (1.0 - float(row["peer_pct"])) * 100.0)
        reasons.append(f"Top {top_pct:.1f}% most unusual hosts over the past 7 days")
    if not reasons:
        reasons.append(f"Burst of {int(row['n_distinct_users_to_host'])} accounts logging on to the host in 1 hour")
    return "; ".join(reasons[:3])


def score_user_features(df_user: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stream day-by-day scoring of user-hour table and aggregate to user-day alerts."""
    log_names = [f"_log_{c}" for c in USER_LOG_COLS]
    for c, lc in zip(USER_LOG_COLS, log_names):
        df_user[lc] = np.log1p(df_user[c].to_numpy(dtype=np.float32).clip(min=0.0))

    days = sorted(df_user["day"].unique().tolist())
    # Split once by day and release original frame to keep memory tiny
    by_day = {d: grp for d, grp in df_user.groupby("day", sort=True)}
    hist_ring: dict[int, pd.DataFrame] = {}

    hour_parts: list[pd.DataFrame] = []
    day_parts: list[pd.DataFrame] = []

    hour_cols = [
        "user_id", "day", "hour_of_day", "hour_bin",
        "primary_src_comp", "top_dst_comp", "n_new_user_dst",
        "score_full", "score_no_ntlm", "score_no_offhours", "score_no_srchost",
        "reason_text", "is_eval_day",
    ]
    out_cols = [
        "entity_type", "entity_id", "user_id", "day", "peak_hour", "peak_time_seconds",
        "primary_src_comp", "top_dst_comp",
        "n_new_user_dst", "n_new_user_dst_day", "n_dst_hosts_day",
        "ntlm_ratio", "is_off_hours", "peer_pct",
        "score_full", "score_no_ntlm", "score_no_offhours", "score_no_srchost",
        "reason_text", "is_eval_day",
    ]

    for d in days:
        cur_raw = by_day.pop(d)
        hist_frames = [hist_ring[hd] for hd in range(max(1, d - ROLLING_DAYS), d) if hd in hist_ring]
        scored = _score_single_day_robust_z(
            cur_raw,
            hist_frames=hist_frames,
            entity_col="user_id",
            log_cols=USER_LOG_COLS,
            peer_signal_col="sum_new_dst_rarity",
        )
        # Keep only tiny history slice for rolling window, evict old days > 7d ago
        hist_ring[d] = cur_raw[["user_id", "sum_new_dst_rarity"] + log_names]
        evict_d = d - ROLLING_DAYS
        if evict_d in hist_ring:
            del hist_ring[evict_d]

        has_new = (scored["n_new_user_dst"].to_numpy() > 0).astype(np.float32)
        score_base = (
            1.6 * scored["z_n_new_user_dst"].to_numpy(dtype=np.float32)
            + 0.9 * scored["z_n_new_src_dst"].to_numpy(dtype=np.float32)
            + 0.6 * scored["z_n_new_user_src"].to_numpy(dtype=np.float32)
            + 0.6 * scored["z_n_dst_hosts"].to_numpy(dtype=np.float32)
            + 0.3 * scored["z_n_logon_success"].to_numpy(dtype=np.float32)
            + 3.0 * np.log1p(scored["sum_new_dst_rarity"].to_numpy(dtype=np.float32))
            + 1.2 * scored["max_dst_rarity"].to_numpy(dtype=np.float32) * has_new
            + 1.2 * scored["s_peer"].to_numpy(dtype=np.float32)
            + 0.3 * scored["fail_ratio"].to_numpy(dtype=np.float32)
        )
        feat_offhours = 0.35 * scored["is_off_hours"].to_numpy(dtype=np.float32)
        feat_srchost = 0.45 * np.log1p(scored["max_src_distinct_users"].to_numpy(dtype=np.float32)) * has_new
        feat_ntlm = (
            2.2
            * scored["ntlm_ratio"].to_numpy(dtype=np.float32)
            * np.log1p(scored["n_ntlm_new_edges"].to_numpy(dtype=np.float32) + 1.0)
            * has_new
        )

        scored["score_no_ntlm"] = (score_base + feat_offhours + feat_srchost).astype(np.float32)
        scored["score_full"] = (scored["score_no_ntlm"].to_numpy() + feat_ntlm).astype(np.float32)
        scored["score_no_offhours"] = (score_base + feat_srchost + feat_ntlm).astype(np.float32)
        scored["score_no_srchost"] = (score_base + feat_offhours + feat_ntlm).astype(np.float32)
        scored["is_eval_day"] = bool(d > WARMUP_DAYS)

        # Keep hours that can cross any threshold (>= MIN_SCORE; the ablation scores are <= score_full)
        # reason_text per hour so V3 can explain the alert hour itself, not the day's peak (maybe still ahead)
        keep_mask = (scored["score_full"] >= MIN_SCORE) | (scored["n_new_user_dst"] > 0)
        kept = scored.loc[keep_mask].copy()
        kept["reason_text"] = kept.apply(_build_user_reason, axis=1) if len(kept) else ""
        hour_parts.append(kept[hour_cols])

        # Aggregate day d to user-day immediately
        idx_peak = scored.groupby("user_id", sort=False)["score_full"].idxmax()
        peak = scored.loc[idx_peak].copy()
        daily_agg = scored.groupby("user_id", sort=False).agg(
            n_new_user_dst_day=("n_new_user_dst", "sum"),
            n_dst_hosts_day=("n_dst_hosts", "sum"),
            max_score_no_ntlm=("score_no_ntlm", "max"),
            max_score_no_offhours=("score_no_offhours", "max"),
            max_score_no_srchost=("score_no_srchost", "max"),
        ).reset_index()

        ad = peak.merge(daily_agg, on="user_id", how="left")
        ad["score_no_ntlm"] = np.maximum(ad["score_no_ntlm"], ad["max_score_no_ntlm"])
        ad["score_no_offhours"] = np.maximum(ad["score_no_offhours"], ad["max_score_no_offhours"])
        ad["score_no_srchost"] = np.maximum(ad["score_no_srchost"], ad["max_score_no_srchost"])

        ad["reason_text"] = ad.apply(_build_user_reason, axis=1)
        ad["entity_type"] = "user"
        ad["entity_id"] = ad["user_id"]
        ad["peak_hour"] = ad["hour_of_day"].astype(np.int32)
        ad["peak_time_seconds"] = (
            (ad["day"].astype(np.int64) - 1) * DAY_SECONDS
            + ad["peak_hour"].astype(np.int64) * HOUR_SECONDS
            + 1
        )
        day_parts.append(ad[out_cols])

    alerts_hour = pd.concat(hour_parts, ignore_index=True)
    alerts_day = pd.concat(day_parts, ignore_index=True)
    alerts_day = alerts_day.sort_values(["day", "score_full"], ascending=[True, False]).reset_index(drop=True)
    return alerts_hour, alerts_day


def score_host_features(df_host: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stream day-by-day scoring of host-hour table (Q3); return (host-hour, host-day) alerts."""
    df_h = df_host.copy()
    df_h["_host_new_rarity"] = df_h["n_new_users_to_host"].to_numpy(dtype=np.float32) / (
        1.0 + df_h["prev_users_on_host"].to_numpy(dtype=np.float32)
    )
    log_names = [f"_log_{c}" for c in HOST_LOG_COLS]
    for c, lc in zip(HOST_LOG_COLS, log_names):
        df_h[lc] = np.log1p(df_h[c].to_numpy(dtype=np.float32).clip(min=0.0))

    days = sorted(df_h["day"].unique().tolist())
    by_day = {d: grp for d, grp in df_h.groupby("day", sort=True)}
    hist_ring: dict[int, pd.DataFrame] = {}
    day_parts: list[pd.DataFrame] = []
    hour_parts: list[pd.DataFrame] = []
    hour_cols = ["dst_comp", "day", "hour_of_day", "n_new_users_to_host", "new_user_ratio", "prev_users_on_host",
                 "sample_new_user", "score_host_q3", "score_host_q3_no_ntlm", "reason_text", "is_eval_day"]

    out_cols = [
        "entity_type", "entity_id", "dst_comp", "day", "peak_hour", "peak_time_seconds",
        "sample_new_user", "n_new_users_to_host", "n_new_users_day",
        "new_user_ratio", "prev_users_on_host", "host_ntlm_ratio", "peer_pct",
        "score_host_q3", "score_host_q3_no_ntlm",
        "reason_text", "is_eval_day",
    ]

    for d in days:
        cur_raw = by_day.pop(d)
        hist_frames = [hist_ring[hd] for hd in range(max(1, d - ROLLING_DAYS), d) if hd in hist_ring]
        scored = _score_single_day_robust_z(
            cur_raw,
            hist_frames=hist_frames,
            entity_col="dst_comp",
            log_cols=HOST_LOG_COLS,
            peer_signal_col="_host_new_rarity",
        )
        hist_ring[d] = cur_raw[["dst_comp", "_host_new_rarity"] + log_names]
        evict_d = d - ROLLING_DAYS
        if evict_d in hist_ring:
            del hist_ring[evict_d]

        host_rarity = 1.0 / (1.0 + scored["prev_users_on_host"].to_numpy(dtype=np.float32))
        has_new = (scored["n_new_users_to_host"].to_numpy() > 0).astype(np.float32)

        scored["score_host_q3_no_ntlm"] = (
            1.8 * scored["z_n_new_users_to_host"].to_numpy(dtype=np.float32)
            + 1.5 * scored["new_user_ratio"].to_numpy(dtype=np.float32) * has_new
            + 2.5 * host_rarity * has_new
            + 0.4 * scored["z_n_distinct_users_to_host"].to_numpy(dtype=np.float32)
            + 1.2 * scored["s_peer"].to_numpy(dtype=np.float32)
        ).astype(np.float32)
        scored["score_host_q3"] = (
            scored["score_host_q3_no_ntlm"].to_numpy()
            + 1.8 * scored["host_ntlm_ratio"].to_numpy(dtype=np.float32) * has_new
        ).astype(np.float32)
        scored["is_eval_day"] = bool(d > WARMUP_DAYS)
        keep_mask = (scored["score_host_q3"] >= MIN_SCORE) | (scored["n_new_users_to_host"] > 0)
        kept = scored.loc[keep_mask].copy()
        kept["reason_text"] = kept.apply(_build_host_reason, axis=1) if len(kept) else ""
        hour_parts.append(kept[hour_cols])

        idx_peak = scored.groupby("dst_comp", sort=False)["score_host_q3"].idxmax()
        peak = scored.loc[idx_peak].copy()
        daily_new = scored.groupby("dst_comp", sort=False)["n_new_users_to_host"].sum().rename("n_new_users_day").reset_index()

        ah = peak.merge(daily_new, on="dst_comp", how="left")
        ah["reason_text"] = ah.apply(_build_host_reason, axis=1)
        ah["entity_type"] = "host"
        ah["entity_id"] = ah["dst_comp"]
        ah["peak_hour"] = ah["hour_of_day"].astype(np.int32)
        ah["peak_time_seconds"] = (
            (ah["day"].astype(np.int64) - 1) * DAY_SECONDS
            + ah["peak_hour"].astype(np.int64) * HOUR_SECONDS
            + 1
        )
        day_parts.append(ah[out_cols])

    alerts_host = pd.concat(day_parts, ignore_index=True)
    alerts_host = alerts_host.sort_values(["day", "score_host_q3"], ascending=[True, False]).reset_index(drop=True)
    return pd.concat(hour_parts, ignore_index=True), alerts_host


def resolve_curated_dir(out_dir: Path, curated_dir: str | None) -> Path | None:
    if curated_dir:
        p = Path(curated_dir)
        return p if p.is_dir() else None
    for cand in (out_dir / "curated", out_dir.parent / "curated"):
        if cand.is_dir():
            return cand
    return None


def enrich_with_curated(
    curated_dir: Path | None,
    alerts_user_day: pd.DataFrame,
    alerts_host_day: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach TV3 curated context: dim_host.role and host_day SMB/RPC fan-out rank (days 1-23)."""
    if curated_dir is None:
        alerts_user_day["dst_role"] = "unknown"
        alerts_user_day["src_fanout_smb_rpc"] = pd.NA
        alerts_user_day["src_fanout_rank_pct"] = np.nan
        alerts_user_day["src_flow_coverage"] = "none"
        alerts_host_day["host_role"] = "unknown"
        return alerts_user_day, alerts_host_day

    con = duckdb.connect()
    dim_host_p = curated_dir / "dim_host.parquet"
    if dim_host_p.is_file():
        dh = con.execute(
            f"SELECT host, role FROM read_parquet('{str(dim_host_p).replace(chr(92), '/')}')"
        ).df()
        role_map = dict(zip(dh["host"], dh["role"]))
        alerts_user_day["dst_role"] = alerts_user_day["top_dst_comp"].map(role_map).fillna("unknown")
        alerts_host_day["host_role"] = alerts_host_day["dst_comp"].map(role_map).fillna("unknown")
    else:
        alerts_user_day["dst_role"] = "unknown"
        alerts_host_day["host_role"] = "unknown"

    host_day_dir = curated_dir / "host_day"
    if host_day_dir.is_dir():
        hd_glob = str(host_day_dir / "day=*" / "*.parquet").replace("\\", "/")
        # Compute daily percent_rank of fanout_smb_rpc on covered days (full/partial = days 1..23)
        fan = con.execute(
            f"""
            WITH base AS (
                SELECT
                    CAST(day AS INTEGER) AS day,
                    host AS primary_src_comp,
                    fanout_smb_rpc AS src_fanout_smb_rpc,
                    flow_coverage AS src_flow_coverage
                FROM read_parquet('{hd_glob}', hive_partitioning = true)
            )
            SELECT
                day,
                primary_src_comp,
                CASE WHEN src_flow_coverage IN ('full', 'partial') THEN src_fanout_smb_rpc ELSE NULL END AS src_fanout_smb_rpc,
                CASE
                    WHEN src_flow_coverage IN ('full', 'partial') AND src_fanout_smb_rpc IS NOT NULL THEN
                        PERCENT_RANK() OVER (
                            PARTITION BY day, CASE WHEN src_flow_coverage IN ('full', 'partial') THEN 1 ELSE 0 END
                            ORDER BY COALESCE(src_fanout_smb_rpc, 0)
                        )
                    ELSE NULL
                END AS src_fanout_rank_pct,
                src_flow_coverage
            FROM base
            """
        ).df()
        alerts_user_day = alerts_user_day.merge(fan, on=["day", "primary_src_comp"], how="left")
        alerts_user_day["src_flow_coverage"] = alerts_user_day["src_flow_coverage"].fillna("none")
    else:
        alerts_user_day["src_fanout_smb_rpc"] = pd.NA
        alerts_user_day["src_fanout_rank_pct"] = np.nan
        alerts_user_day["src_flow_coverage"] = "none"

    con.close()
    print(f"[b3] Enriched alerts with TV3 curated tables from {curated_dir}")
    return alerts_user_day, alerts_host_day


def attach_redteam_labels(
    out_dir: Path,
    alerts_user_day: pd.DataFrame,
    alerts_host_day: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach ground-truth red team flags strictly AFTER scoring for internal Q6/Q3 verification."""
    rt_dir = out_dir / "redteam"
    if not rt_dir.is_dir():
        alerts_user_day["is_redteam"] = False
        alerts_user_day["rt_event_count"] = 0
        alerts_host_day["is_redteam_target"] = False
        return alerts_user_day, alerts_host_day

    rt_glob = str(rt_dir / "day=*" / "*.parquet").replace("\\", "/")
    con = duckdb.connect()
    rt = con.execute(
        f'SELECT CAST(time AS BIGINT) AS time, "user" AS user_id, src_comp, dst_comp, CAST(day AS INTEGER) AS day '
        f"FROM read_parquet('{rt_glob}', hive_partitioning = true)"
    ).df()
    con.close()

    rt_ud = rt.groupby(["user_id", "day"], as_index=False).size().rename(columns={"size": "rt_event_count"})
    rt_ud["is_redteam"] = True
    alerts_user_day = alerts_user_day.merge(rt_ud, on=["user_id", "day"], how="left")
    alerts_user_day["is_redteam"] = alerts_user_day["is_redteam"].eq(True)
    alerts_user_day["rt_event_count"] = alerts_user_day["rt_event_count"].fillna(0).astype(np.int32)

    rt_hd = rt[["dst_comp", "day"]].drop_duplicates()
    rt_hd["is_redteam_target"] = True
    alerts_host_day = alerts_host_day.merge(rt_hd, on=["dst_comp", "day"], how="left")
    alerts_host_day["is_redteam_target"] = alerts_host_day["is_redteam_target"].eq(True)

    return alerts_user_day, alerts_host_day


def check_finite(alerts_user_day: pd.DataFrame, alerts_host_day: pd.DataFrame) -> None:
    """Fail on NaN/Inf scores. Recall and latency come from evaluate_q6.py (causal per-day threshold)."""
    for name, df, cols in (
        ("alerts_user_day", alerts_user_day, ["score_full", "score_no_ntlm", "score_no_offhours", "score_no_srchost"]),
        ("alerts_host_day", alerts_host_day, ["score_host_q3", "score_host_q3_no_ntlm"]),
    ):
        for c in cols:
            if not np.isfinite(df[c].to_numpy()).all():
                raise AssertionError(f"Non-finite values detected in {name}.{c}")
    print("[b3] PASS finite-score check (0 NaN / 0 Inf across all score columns)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Score TV4 b2 feature tables and produce b3 alert Parquet files.")
    ap.add_argument(
        "--out",
        default=os.environ.get("LANL_OUT"),
        required=os.environ.get("LANL_OUT") is None,
        help="LANL Parquet output directory (or set LANL_OUT env var)",
    )
    ap.add_argument("--curated-dir", default=None, help="Optional explicit path to TV3 curated/ folder")
    args = ap.parse_args()
    out_dir = Path(args.out)
    tv4_dir = out_dir / "tv4"
    curated_dir = resolve_curated_dir(out_dir, args.curated_dir)

    user_feat_p = tv4_dir / "features_user_hour.parquet"
    host_feat_p = tv4_dir / "features_host_hour.parquet"
    if not user_feat_p.is_file() or not host_feat_p.is_file():
        sys.exit(f"Missing b2 feature files in {tv4_dir}. Run analysis/run_features.py first.")

    t0 = time.time()
    df_user = pd.read_parquet(user_feat_p)
    df_host = pd.read_parquet(host_feat_p)
    miss_u = validate_columns(df_user.columns, "user_hour")
    miss_h = validate_columns(df_host.columns, "host_hour")
    if miss_u or miss_h:
        raise AssertionError(f"Feature schema mismatch: user missing={miss_u}, host missing={miss_h}")
    print(f"[b3] Loaded features: user_hour={len(df_user):,}, host_hour={len(df_host):,} ({time.time() - t0:.1f}s)")

    t1 = time.time()
    alerts_user_hour, alerts_user_day = score_user_features(df_user)
    print(f"[b3] Scored user alerts: hour={len(alerts_user_hour):,}, day={len(alerts_user_day):,} ({time.time() - t1:.1f}s)")

    t2 = time.time()
    alerts_host_hour, alerts_host_day = score_host_features(df_host)
    print(f"[b3] Scored host Q3 alerts: hour={len(alerts_host_hour):,}, day={len(alerts_host_day):,} ({time.time() - t2:.1f}s)")

    alerts_user_day, alerts_host_day = enrich_with_curated(curated_dir, alerts_user_day, alerts_host_day)
    alerts_user_day, alerts_host_day = attach_redteam_labels(out_dir, alerts_user_day, alerts_host_day)

    p_uh = tv4_dir / "alerts_user_hour.parquet"
    p_ud = tv4_dir / "alerts_user_day.parquet"
    p_hd = tv4_dir / "alerts_host_day.parquet"
    p_hh = tv4_dir / "alerts_host_hour.parquet"
    alerts_host_hour.to_parquet(p_hh, index=False, compression="zstd")
    alerts_user_hour.to_parquet(p_uh, index=False, compression="zstd")
    alerts_user_day.to_parquet(p_ud, index=False, compression="zstd")
    alerts_host_day.to_parquet(p_hd, index=False, compression="zstd")
    print(f"[b3] Wrote {p_uh.name} ({p_uh.stat().st_size / 1e6:.1f} MB), "
          f"{p_ud.name} ({p_ud.stat().st_size / 1e6:.1f} MB), "
          f"{p_hd.name} ({p_hd.stat().st_size / 1e6:.1f} MB), {p_hh.name} ({p_hh.stat().st_size / 1e6:.1f} MB)")

    check_finite(alerts_user_day, alerts_host_day)
    print("[b3] Next: python analysis/apply_exclusions.py --apply-rules, then analysis/evaluate_q6.py")


if __name__ == "__main__":
    main()
