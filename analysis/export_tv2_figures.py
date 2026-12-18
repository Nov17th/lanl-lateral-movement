#!/usr/bin/env python3
"""Export self-contained interactive V1/V9 figures from measured derived tables."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd
import plotly.express as px
from dashboard.style import style_figure
from dashboard.views.network_rhythm import timeline
from dashboard.views.scaling import capacity_chart, comparison, decision_chart, three_config_chart


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    if args.data.resolve() == ROOT or ROOT in args.data.resolve().parents:
        parser.error("Keep generated figures outside Git")
    out = args.data / "figures"
    out.mkdir(exist_ok=True)
    hourly = pd.read_parquet(args.data / "network_hourly.parquet")
    runs = pd.read_parquet(args.data / "scaling_results.parquet")
    acf = pd.read_parquet(args.data / "network_acf.parquet")
    figures = {
        "v1-auth-hourly": timeline(hourly, "auth_logons", "LogOn"),
        "v1-flows-hourly": timeline(hourly[hourly.day <= 23], "flow_count", "Flow"),
        "v1-flow-bytes-hourly": timeline(hourly[hourly.day <= 23], "flow_bytes", "Byte"),
        "v1-auth-acf": style_figure(px.line(acf[acf.metric == "auth_logons"], x="lag_hours", y="acf",
                              title="Auth LogOn · ACF · relative days 1–58")),
        "v9-total-runtime": comparison(runs),
        "v9-query-runtime": comparison(runs, "query_seconds"),
    }
    if (args.data / "capacity_results.parquet").is_file():
        figures["v9-concurrent-refreshes"], _ = capacity_chart(
            pd.read_parquet(args.data / "capacity_results.parquet"))
    if (args.data / "tuned_scale_results.parquet").is_file() and (args.data / "spark_cluster_results.parquet").is_file():
        figure, _ = decision_chart(pd.read_parquet(args.data / "tuned_scale_results.parquet"),
                                   pd.read_parquet(args.data / "spark_cluster_results.parquet"))
        if figure is not None:
            figures["v9-engine-choice"] = figure
    if (args.data / "three_config_results.parquet").is_file():
        figures["v9-three-config-trend"], _ = three_config_chart(
            pd.read_parquet(args.data / "three_config_results.parquet"))
    notes = ("Time is relative to the start of the LANL dataset. The reference band shows past variation. "
             "Flow coverage is higher on days 1–15 and partial on days 16–23.")
    for name, figure in figures.items():
        detail = notes
        if name == "v9-engine-choice":
            detail = ("Decision: keep DuckDB on one Mac for the measured hourly query. "
                      "Bars show the median runtime over three correct runs. Whiskers span the fastest and "
                      "slowest runs. 16× and 32× repeat and time-shift the same 58-day data. "
                      "The dotted line marks an illustrative target of 60 seconds. Spark timings exclude "
                      "staging byte-identical input on both hosts.")
        elif name == "v9-three-config-trend":
            detail = ("DuckDB on one Mac, Spark Standalone on one Mac worker, and Spark Standalone "
                      "on Mac and Windows workers. Each point is the median of three correct runs; "
                      "whiskers show min–max. Lines connect the measured doubling levels. "
                      "Inputs repeat and time-shift the same 58-day observations. Spark timings "
                      "exclude staging the mirrored data; see three_config_metadata.json.")
        elif name == "v9-concurrent-refreshes":
            detail = ("Real 58-day input; x is the number of DuckDB refreshes started together and y is "
                      "completion time for the entire batch. Each point is the median of three correct batches; "
                      "whiskers show their min–max. The benchmark measures concurrent reads on one host.")
        elif name.startswith("v9"):
            outcomes = [f"{engine} day {day}: {(group.status == 'ok').sum()}/{len(group)} completed"
                        for (engine, day), group in runs.groupby(["engine", "days"])]
            detail = ("Read machine, resource budget and cache conditions in scaling_metadata.json. "
                      "Only successful runs enter the plot; "
                      "see scaling_results.csv for every outcome. " + "; ".join(outcomes))
        html = figure.to_html(full_html=True, include_plotlyjs=True)
        html = html.replace("<body>", "<body><p>" + detail + "</p>", 1)
        (out / (name + ".html")).write_text(html)
    print(f"Exported {len(figures)} standalone HTML figures to {out}")


if __name__ == "__main__":
    main()
