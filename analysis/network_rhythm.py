#!/usr/bin/env python3
"""Q1/V1: real hourly activity, causal descriptive bands and within-regime ACF."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import duckdb
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import acf
from analysis.tv2_common import input_files, duckdb_workload

BAND_METHOD = ("Previous 4 weeks at the same relative hour, 7-day cycle position and coverage regime; "
               "median +/- max(3*1.4826*MAD, 0.30*median), lower bound clipped at zero; "
               "first comparison from day 8; Limited history for 1-2 previous matching weeks")


def add_band(data, metric, regime, minimum_fraction=0.30):
    """Compare the same hour of the 7-day cycle across up to four previous weeks."""
    result = data.copy()
    for name in ("median", "lower", "upper", "history"):
        result[metric + "_" + name] = np.nan
    for i, row in result.iterrows():
        history = data[(data.hour_bin < row.hour_bin) & (data.hour_bin >= row.hour_bin - 4 * 168)
                       & ((row.hour_bin - data.hour_bin) % 168 == 0)
                       & (data.hour == row.hour) & (data[regime] == row[regime])][metric].dropna()
        if history.empty or pd.isna(row[metric]):
            continue
        median = float(history.median())
        spread = max(3 * 1.4826 * float((history - median).abs().median()), minimum_fraction * median)
        result.loc[i, [metric + "_median", metric + "_lower", metric + "_upper", metric + "_history"]] = [median, max(0, median - spread), median + spread, len(history)]
    return result


def acf_rows(values, metric, regime):
    x = np.asarray(values, dtype=float)
    if len(x) < 4 or not np.isfinite(x).all() or np.std(x) == 0:
        return []
    limit = min(168, len(x) // 2)
    correlations = acf(x, nlags=limit, fft=True, missing="raise", result_object=False)
    return [{"metric": metric, "regime": regime, "lag_hours": lag, "acf": float(value), "n_hours": len(x)}
            for lag, value in enumerate(correlations)]


def build(root, out):
    root, out = Path(root), Path(out)
    auth, flows, items = input_files(root, 58)
    if len(auth) != 58 or len(flows) != 29 or {r["day"] for r in items if r["layer"] == "clean"} != set(range(1, 59)):
        raise ValueError("V1 requires the complete pinned 58-day auth / 29-partition flow snapshot")
    actual = duckdb_workload(auth, flows)
    if any(not 0 <= row[0] < 58 * 24 for row in actual):
        raise ValueError("Event outside the expected 58-day relative-hour range")
    counts = pd.DataFrame(actual, columns=["hour_bin", "auth_logons", "flow_count", "flow_bytes"])
    grid = pd.DataFrame({"hour_bin": np.arange(58 * 24)})
    data = grid.merge(counts, on="hour_bin", how="left").fillna(0)
    for name in ["hour_bin", "auth_logons", "flow_count", "flow_bytes"]:
        data[name] = data[name].astype("int64")
    data["day"] = data.hour_bin // 24 + 1
    data["hour"] = data.hour_bin % 24
    daily = data.groupby("day").flow_count.sum()
    reference = daily.loc[1:15].median()
    regimes = {d: "none" if n == 0 else "full" if n / reference >= .5 else "partial" if n / reference >= .05 else "sparse"
               for d, n in daily.items()}
    data["flow_coverage"] = data.day.map(regimes)
    data["auth_coverage"] = "observed"
    if int(data.auth_logons.sum()) != 124409154 or int(data.flow_count.sum()) != 129977412:
        raise ValueError("Hourly totals differ from the verified snapshot")
    data.loc[data.flow_coverage == "none", ["flow_count", "flow_bytes"]] = np.nan
    for metric, regime in [("auth_logons", "auth_coverage"), ("flow_count", "flow_coverage"), ("flow_bytes", "flow_coverage")]:
        data = add_band(data, metric, regime)
    correlations = acf_rows(data.auth_logons, "auth_logons", "auth_days_1_58")
    for metric in ("flow_count", "flow_bytes"):
        for label, days in [("full_days_1_15", (1, 15)), ("partial_days_16_23", (16, 23))]:
            correlations += acf_rows(data.loc[data.day.between(*days), metric], metric, label)
    out.mkdir(parents=True, exist_ok=True)
    data.to_parquet(out / "network_hourly.parquet", index=False)
    pd.DataFrame(correlations).to_parquet(out / "network_acf.parquet", index=False)
    input_rows = {}
    with duckdb.connect() as con:
        for layer, paths in [("clean_auth", auth), ("raw_flows", flows)]:
            input_rows[layer] = con.read_parquet(paths, hive_partitioning=False).count("*").fetchall()[0][0]
    meta = {"generated_at": datetime.now(timezone.utc).isoformat(), "source": "checksum-verified HDFS exports",
            "inputs_manifest_sha256": hashlib.sha256((root / "inputs.json").read_bytes()).hexdigest(),
            "input_files": len(items), "input_rows": input_rows, "clean_logons": int(data.auth_logons.sum()),
            "flow_rows_all_days": int(data.flow_count.sum()), "flow_rows_days_1_23": int(data.loc[data.day <= 23, "flow_count"].sum()),
            "relative_hours": len(data), "flow_coverage_days": pd.Series(regimes).value_counts().to_dict(),
            "band": BAND_METHOD,
            "flow_display_days": [1, 23], "time": "One-based anonymized seconds; no calendar dates or timezone inference",
            "acf_at_24_168": [r for r in correlations if r["lag_hours"] in (24, 168)],
            "peak_relative_hours": data.groupby("hour").auth_logons.median().nlargest(8).index.astype(int).tolist()}
    (out / "network_metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=2))
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if args.out.resolve() == ROOT or ROOT in args.out.resolve().parents:
        p.error("Keep generated analysis tables outside Git")
    build(args.inputs, args.out)
