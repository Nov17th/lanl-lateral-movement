#!/usr/bin/env python3
"""Validate and combine the three V9 load-test configurations for plotting."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.run_v9_scale import expected_hash


LOADS = (1, 2, 4, 8, 16, 32)
CONFIGS = ("DuckDB · 1 Mac", "Spark · 1 Mac", "Spark · Mac + Windows")


def read_runs(path, config):
    runs = pd.read_csv(path)
    runs["configuration"] = config
    if config != CONFIGS[0]:
        metadata = json.loads(path.with_name("cluster_metadata.json").read_text())
        hosts = metadata["required_hosts"]
        host_count = 1 if config == CONFIGS[1] else 2
        if (len(set(hosts)) != host_count or metadata["cores_max"] != 4 * host_count
                or metadata["executor_cores"] != 4 or metadata["executor_memory"] != "3g"
                or metadata["shuffle_partitions"] != 8):
            raise ValueError(f"Unexpected Spark worker settings: {path}")
        runs["required_hosts"] = json.dumps(hosts)
    return runs


def validate(runs, hourly, allow_missing=False):
    expected = {load: expected_hash(hourly, load) for load in LOADS}
    selected = runs[runs.copies.isin(LOADS)].copy()
    counts = selected.groupby(["configuration", "copies"]).size()
    required_configs = CONFIGS[:2] if allow_missing else CONFIGS
    if not {(config, load) for config in required_configs for load in LOADS}.issubset(counts.index):
        raise ValueError("Missing required configuration/load combinations")
    if set(selected.configuration) != set(CONFIGS):
        raise ValueError("Expected all three configurations")
    if not counts.eq(3).all():
        raise ValueError("Each configuration/load combination needs three runs")
    if selected.duplicated(["configuration", "copies", "repeat"]).any():
        raise ValueError("Duplicate repeat")
    if not selected.status.eq("ok").all():
        raise ValueError("Failed or invalid run present")
    if not selected.apply(lambda row: row.result_hash == expected[row.copies], axis=1).all():
        raise ValueError("Output hash mismatch")
    if not selected.groupby("copies")[["input_rows", "input_bytes", "input_files"]].nunique().eq(1).all().all():
        raise ValueError("Input inventory differs at a shared load")
    for row in selected.itertuples():
        if row.configuration.startswith("Spark"):
            tasks = json.loads(row.successful_tasks_by_host)
            failures = json.loads(row.failed_tasks_by_host)
            required = set(json.loads(row.required_hosts))
            if failures or {host for host, count in tasks.items() if count > 0} != required:
                raise ValueError(f"Worker distribution invalid: {row.configuration} {row.copies}×")
    selected["configuration"] = pd.Categorical(selected.configuration, CONFIGS, ordered=True)
    return selected.sort_values(["configuration", "copies", "repeat"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duckdb", type=Path, required=True)
    parser.add_argument("--spark-one", type=Path, required=True)
    parser.add_argument("--spark-two-existing", type=Path, required=True)
    parser.add_argument("--spark-two-missing", type=Path)
    parser.add_argument("--allow-missing", action="store_true",
                        help="Export an interim result with gaps for unmeasured two-worker levels")
    parser.add_argument("--hourly", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    parts = [
        read_runs(args.duckdb, CONFIGS[0]),
        read_runs(args.spark_one, CONFIGS[1]),
        read_runs(args.spark_two_existing, CONFIGS[2]),
    ]
    if args.spark_two_missing is not None:
        parts.append(read_runs(args.spark_two_missing, CONFIGS[2]))
    selected = validate(pd.concat(parts, ignore_index=True), pd.read_parquet(args.hourly),
                        allow_missing=args.allow_missing)
    args.out.mkdir(parents=True, exist_ok=True)
    selected.to_parquet(args.out / "three_config_results.parquet", index=False)
    selected.to_csv(args.out / "three_config_results.csv", index=False)
    metadata = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "loads": LOADS, "repeats_per_configuration_load": 3,
        "unmeasured_two_worker_loads": sorted(set(LOADS) - set(
            selected.loc[selected.configuration == CONFIGS[2], "copies"])),
        "two_worker_cohorts": "The 1×, 16× and 32× runs were recorded in a prior session",
        "query": "V1 hourly auth/flow aggregate; identical projected time-shifted input",
        "source_observations": "58 real LANL days repeated and time-shifted, not independent days",
        "duckdb": "One Mac; four threads; 3 GiB DuckDB memory and temp limits",
        "spark_one": "Spark Standalone; one Mac worker; four executor cores and 3g executor heap",
        "spark_two": "Spark Standalone; Mac and Windows workers; four executor cores and 3g executor heap per worker",
        "timing": "Fresh driver process wall time; excludes data staging and worker/master startup",
        "limits": "OS cache uncontrolled; Spark driver and worker processes use additional memory beyond executor heap",
        "input_placement": "Byte-identical projected Parquet mirrored on Mac and Windows for two-host Spark",
    }
    (args.out / "three_config_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(selected.groupby(["configuration", "copies"], observed=True).wall_seconds.median().to_string())


if __name__ == "__main__":
    main()
