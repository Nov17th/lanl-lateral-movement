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
from dashboard.views.scaling import comparison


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
    notes = "LANL relative time; descriptive reference band, not an attack score. Flows: full days 1–15, partial 16–23."
    for name, figure in figures.items():
        detail = notes
        if name.startswith("v9"):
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
