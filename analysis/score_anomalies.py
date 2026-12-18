#!/usr/bin/env python3
"""TV4 b3: Causal 7-day rolling anomaly scoring with explainable reasons (Q2).

Scoring design (no clean baseline period in LANL):
  1. Strictly causal 7-day rolling window [d-7, d-1] per entity (never uses future days 31-58).
  2. Robust Z-score on log1p(x) using median/MAD with floor SIGMA_MIN=0.35 and cap 10.0.
  3. Peer rank S_peer: where this hour's signal falls among ALL entity-hours of the past 7 days
     (not the same day, which would need hours that have not happened yet). It still guards against
     an entity whose own baseline is already noisy (e.g. C17693).
  4. Warm-up flag is_eval_day = (day >= 4) excluding days 1-3 from Q6 evaluation.
  5. Streaming day-by-day window keeps peak RAM under ~500 MB on 6.38M user-hour rows.
  6. Outputs 4 user ablation scores + English reason_text + TV5 InvestigationContext fields.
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
) -> pd.DataFrame:
    """Attach TV3 curated context: dim_host.role and host_day SMB/RPC fan-out rank (days 1-23)."""
    if curated_dir is None:
        alerts_user_day["dst_role"] = "unknown"
        alerts_user_day["src_fanout_smb_rpc"] = pd.NA
        alerts_user_day["src_fanout_rank_pct"] = np.nan
        alerts_user_day["src_flow_coverage"] = "none"
        return alerts_user_day

    con = duckdb.connect()
    dim_host_p = curated_dir / "dim_host.parquet"
    if dim_host_p.is_file():
        dh = con.execute(
            f"SELECT host, role FROM read_parquet('{str(dim_host_p).replace(chr(92), '/')}')"
        ).df()
        role_map = dict(zip(dh["host"], dh["role"]))
        alerts_user_day["dst_role"] = alerts_user_day["top_dst_comp"].map(role_map).fillna("unknown")
    else:
        alerts_user_day["dst_role"] = "unknown"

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
    return alerts_user_day


FANOUT_COLS = ("src_fanout_smb_rpc", "src_fanout_rank_pct", "src_flow_coverage")


def fanout_so_far(flows_dir: Path, curated_dir: Path | None, alerts_user_hour: pd.DataFrame) -> pd.DataFrame:
    """Attach the SMB/RPC fan-out of each hour's source host, counted from 00:00 to the end of that hour.

    Same definition as TV3's host_day.fanout_smb_rpc and its rank_all (distinct dst on port 135/139/445,
    percent_rank among all host_day hosts of the day, days with flow_coverage full/partial only), but cut at
    hour h so an alert raised at the end of hour h sees no later flow. At hour 23 it equals the whole-day value.
    """
    hd_dir = curated_dir / "host_day" if curated_dir is not None else None
    if hd_dir is None or not hd_dir.is_dir() or not flows_dir.is_dir():
        out = alerts_user_hour.copy()
        out["src_fanout_smb_rpc"] = pd.NA
        out["src_fanout_rank_pct"] = np.nan
        out["src_flow_coverage"] = "none"
        return out
    hd_glob = str(hd_dir / "day=*" / "*.parquet").replace("\\", "/")
    fl_glob = str(flows_dir / "day=*" / "*.parquet").replace("\\", "/")
    con = duckdb.connect()
    con.register("uh", alerts_user_hour.assign(_row=np.arange(len(alerts_user_hour))))
    out = con.execute(
        f"""
        WITH fl AS (
            SELECT CAST(day AS INTEGER) AS day, src_comp, dst_comp, dst_port,
                   CAST(((time - 1) % {DAY_SECONDS}) // {HOUR_SECONDS} AS INTEGER) AS h
            FROM read_parquet('{fl_glob}', hive_partitioning = true)
        ),
        pair AS (   -- first hour of each (source, destination) on SMB/RPC that day
            SELECT day, src_comp AS host, dst_comp, min(h) AS h FROM fl
            WHERE dst_port IN ('135', '139', '445') GROUP BY ALL
        ),
        new_dst AS (SELECT day, host, h, count(*) AS n FROM pair GROUP BY ALL),
        hd AS (
            SELECT CAST(day AS INTEGER) AS day, host, flow_coverage
            FROM read_parquet('{hd_glob}', hive_partitioning = true)
        ),
        grid AS (   -- every host of a covered day, at every hour: distinct destinations so far
            SELECT hd.day, hd.host, hrs.range::INTEGER AS h,
                   sum(coalesce(new_dst.n, 0)) OVER (PARTITION BY hd.day, hd.host ORDER BY hrs.range) AS n_so_far
            FROM hd CROSS JOIN range(24) AS hrs
            LEFT JOIN new_dst ON new_dst.day = hd.day AND new_dst.host = hd.host AND new_dst.h = hrs.range
            WHERE hd.flow_coverage IN ('full', 'partial')
        ),
        ranked AS (
            SELECT day, host, h, n_so_far,
                   percent_rank() OVER (PARTITION BY day, h ORDER BY n_so_far) AS rank_so_far
            FROM grid
        )
        SELECT uh.*,
               ranked.n_so_far::BIGINT AS src_fanout_smb_rpc,
               ranked.rank_so_far AS src_fanout_rank_pct,
               coalesce(hd.flow_coverage, 'none') AS src_flow_coverage
        FROM uh
        LEFT JOIN ranked ON ranked.day = uh.day AND ranked.host = uh.primary_src_comp
                        AND ranked.h = uh.hour_of_day
        LEFT JOIN hd ON hd.day = uh.day AND hd.host = uh.primary_src_comp
        ORDER BY uh._row
        """
    ).df().drop(columns="_row")
    con.close()
    if len(out) != len(alerts_user_hour):
        raise AssertionError("fan-out join changed the number of alert hours")
    print(f"[b3] SMB/RPC fan-out up to each alert hour from {flows_dir}")
    return out


def attach_redteam_labels(
    out_dir: Path,
    alerts_user_day: pd.DataFrame,
) -> pd.DataFrame:
    """Attach ground-truth red team flags strictly AFTER scoring for internal Q6 verification."""
    rt_dir = out_dir / "redteam"
    if not rt_dir.is_dir():
        alerts_user_day["is_redteam"] = False
        alerts_user_day["rt_event_count"] = 0
        return alerts_user_day

    rt_glob = str(rt_dir / "day=*" / "*.parquet").replace("\\", "/")
    con = duckdb.connect()
    rt = con.execute(
        f'SELECT "user" AS user_id, CAST(day AS INTEGER) AS day '
        f"FROM read_parquet('{rt_glob}', hive_partitioning = true)"
    ).df()
    con.close()

    rt_ud = rt.groupby(["user_id", "day"], as_index=False).size().rename(columns={"size": "rt_event_count"})
    rt_ud["is_redteam"] = True
    alerts_user_day = alerts_user_day.merge(rt_ud, on=["user_id", "day"], how="left")
    alerts_user_day["is_redteam"] = alerts_user_day["is_redteam"].eq(True)
    alerts_user_day["rt_event_count"] = alerts_user_day["rt_event_count"].fillna(0).astype(np.int32)
    return alerts_user_day


def check_finite(alerts_user_day: pd.DataFrame) -> None:
    """Fail on NaN/Inf scores. Recall and latency come from evaluate_q6.py (causal per-day threshold)."""
    for c in ("score_full", "score_no_ntlm", "score_no_offhours", "score_no_srchost"):
        if not np.isfinite(alerts_user_day[c].to_numpy()).all():
            raise AssertionError(f"Non-finite values detected in alerts_user_day.{c}")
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
    if not user_feat_p.is_file():
        sys.exit(f"Missing b2 feature files in {tv4_dir}. Run analysis/run_features.py first.")

    t0 = time.time()
    df_user = pd.read_parquet(user_feat_p)
    miss_u = validate_columns(df_user.columns, "user_hour")
    if miss_u:
        raise AssertionError(f"Feature schema mismatch: user missing={miss_u}")
    print(f"[b3] Loaded features: user_hour={len(df_user):,} ({time.time() - t0:.1f}s)")

    t1 = time.time()
    alerts_user_hour, alerts_user_day = score_user_features(df_user)
    print(f"[b3] Scored user alerts: hour={len(alerts_user_hour):,}, day={len(alerts_user_day):,} ({time.time() - t1:.1f}s)")

    alerts_user_day = enrich_with_curated(curated_dir, alerts_user_day)
    alerts_user_hour = fanout_so_far(out_dir / "flows", curated_dir, alerts_user_hour)
    alerts_user_day = attach_redteam_labels(out_dir, alerts_user_day)

    p_uh = tv4_dir / "alerts_user_hour.parquet"
    p_ud = tv4_dir / "alerts_user_day.parquet"
    alerts_user_hour.to_parquet(p_uh, index=False, compression="zstd")
    alerts_user_day.to_parquet(p_ud, index=False, compression="zstd")
    print(f"[b3] Wrote {p_uh.name} ({p_uh.stat().st_size / 1e6:.1f} MB), "
          f"{p_ud.name} ({p_ud.stat().st_size / 1e6:.1f} MB)")

    check_finite(alerts_user_day)
    print("[b3] Next: python analysis/apply_exclusions.py --apply-rules, then analysis/evaluate_q6.py")


if __name__ == "__main__":
    main()
