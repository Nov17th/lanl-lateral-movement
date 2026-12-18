"""V9: engine choice from real data, concurrency and labelled load tests."""
import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
import streamlit as st

from dashboard.style import AMBER, BLUE, style_figure
from dashboard import tv2_data


def comparison(data, column="wall_seconds"):
    ok = data[data.status == "ok"]
    summary = ok.groupby(["engine", "days"], as_index=False).agg(seconds=(column, "median"),
                 minimum=(column, "min"), maximum=(column, "max"), peak_rss_gib=("peak_process_tree_rss_gib", "max"),
                 input_bytes=("input_bytes", "first"), input_rows=("input_rows", "first"), successes=("repeat", "count"))
    # Keep a gap at sizes where an engine did not complete successfully.
    summary = summary.set_index(["engine", "days"]).reindex(pd.MultiIndex.from_product(
        [sorted(data.engine.unique()), sorted(data.days.unique())], names=["engine", "days"])).reset_index()
    summary["error_plus"] = summary.maximum - summary.seconds
    summary["error_minus"] = summary.seconds - summary.minimum
    fig = px.line(summary, x="days", y="seconds", color="engine", markers=True,
                  error_y="error_plus", error_y_minus="error_minus", hover_data=["input_bytes", "input_rows", "peak_rss_gib", "successes"],
                  title="Median runtime and min–max range of completed runs",
                  labels={"days": "Input days", "seconds": "Seconds", "engine": "Engine"})
    return style_figure(fig)


def capacity_chart(data):
    batches = data.groupby(["fanout", "repeat"], as_index=False).agg(
        seconds=("batch_seconds", "max"), peak_rss_gib=("peak_batch_rss_gib", "max"),
        completed=("status", lambda values: (values == "ok").sum()))
    batches = batches[batches.completed == batches.fanout]
    summary = batches.groupby("fanout", as_index=False).agg(
        seconds=("seconds", "median"), minimum=("seconds", "min"),
        maximum=("seconds", "max"), peak_rss_gib=("peak_rss_gib", "max"),
        repeats=("repeat", "count"))
    summary["error_plus"] = summary.maximum - summary.seconds
    summary["error_minus"] = summary.seconds - summary.minimum
    figure = px.line(summary, x="fanout", y="seconds", markers=True,
                     error_y="error_plus", error_y_minus="error_minus",
                     hover_data=["peak_rss_gib", "repeats"],
                     title=f"Eight concurrent refreshes finish in {summary.loc[summary.fanout == 8, 'seconds'].iloc[0]:.1f} s" if 8 in summary.fanout.values else "DuckDB refresh time as concurrent demand grows",
                     labels={"fanout": "Concurrent refreshes", "seconds": "Batch completion time (seconds)"})
    figure.update_xaxes(tickvals=summary.fanout.tolist())
    figure.update_yaxes(rangemode="tozero")
    return style_figure(figure), summary


def decision_chart(tuned, cluster):
    """Show the direct engine choice at the two shared, larger load levels."""
    configs = (("One Mac · DuckDB, 8 threads", tuned[tuned.duckdb_threads == 8], BLUE),
               ("Two hosts · Spark, 8 executor cores", cluster, AMBER))
    figure = go.Figure()
    summary = {}
    for label, runs, color in configs:
        valid = runs[(runs.copies.isin((16, 32))) & (runs.status == "ok")]
        grouped = valid.groupby("copies").wall_seconds.agg(["median", "min", "max", "count"])
        if not {16, 32}.issubset(grouped.index):
            return None, None
        grouped = grouped.loc[[16, 32]]
        if (grouped["count"] != 3).any():
            return None, None
        summary[label] = grouped
        figure.add_bar(
            name=label, x=["16×", "32×"], y=grouped["median"],
            marker_color=color, text=[f"{v:.1f} s" for v in grouped["median"]],
            textposition="outside", cliponaxis=False,
            error_y={"type": "data", "array": grouped["max"] - grouped["median"],
                     "arrayminus": grouped["median"] - grouped["min"], "visible": True},
            hovertext=[f"{copies}× · {label}<br>Median: {row['median']:.2f} s"
                       f"<br>Range: {row['min']:.2f}–{row['max']:.2f} s"
                       f"<br>Correct runs: {int(row['count'])}/3"
                       for copies, row in grouped.iterrows()],
            hovertemplate="%{hovertext}<extra></extra>",
        )
    duck = summary[configs[0][0]]["median"]
    spark = summary[configs[1][0]]["median"]
    title = ("One Mac finishes sooner at both measured large loads"
             if (duck < spark).all() else "Single-host DuckDB versus two-host Spark")
    style_figure(figure)
    figure.update_layout(title=title, barmode="group", height=425,
                         xaxis_title="Copies of the 58-day snapshot",
                         yaxis_title="Median refresh time (seconds)",
                         margin={"l": 25, "r": 25, "t": 65, "b": 75})
    figure.update_yaxes(rangemode="tozero", range=[0, max(155, float(spark.max()) * 1.25)])
    figure.add_hline(y=60, line_dash="dot", line_color="#64748b",
                     annotation_text="Proposed 60 s", annotation_position="top left")
    return figure, summary


def three_config_chart(runs):
    """Compare measured load trends with a fixed per-worker core/heap budget."""
    labels = ("DuckDB · 1 Mac", "Spark · 1 Mac", "Spark · Mac + Windows")
    colors = (BLUE, "#64748b", AMBER)
    loads = (1, 2, 4, 8, 16, 32)
    figure = go.Figure()
    summary = {}
    for label, color in zip(labels, colors):
        valid = runs[(runs.configuration == label) & (runs.status == "ok")]
        grouped = valid.groupby("copies").wall_seconds.agg(["median", "min", "max", "count"])
        grouped = grouped.reindex(loads)
        summary[label] = grouped
        figure.add_scatter(
            name=label, mode="lines+markers", x=[f"{load}×" for load in loads],
            y=grouped["median"], connectgaps=False,
            line={"color": color, "width": 3}, marker={"size": 9},
            error_y={"type": "data", "array": grouped["max"] - grouped["median"],
                     "arrayminus": grouped["median"] - grouped["min"], "visible": True},
            customdata=[[load, int(row["count"]), row["min"], row["max"]]
                        for load, row in grouped.fillna({"count": 0}).iterrows()],
            hovertemplate=("%{fullData.name}<br>Load: %{customdata[0]}×"
                           "<br>Median: %{y:.2f} s<br>Range: %{customdata[2]:.2f}–%{customdata[3]:.2f} s"
                           "<br>Correct runs: %{customdata[1]}/3<extra></extra>"),
        )
    style_figure(figure)
    missing = [f"{load}×" for load, median in summary[labels[2]]["median"].items()
               if pd.isna(median)]
    title = (f"Runtime by input size · Spark two workers pending at {', '.join(missing)}"
             if missing else "Runtime as the repeated input grows from 1× to 32×")
    figure.update_layout(title=title,
                         xaxis_title="Copies of the 58-day snapshot (each step doubles load)",
                         yaxis_title="Median total runtime (seconds)", height=500,
                         margin={"l": 25, "r": 25, "t": 65, "b": 75})
    figure.update_yaxes(rangemode="tozero")
    return figure, summary


def load_chart(data, windows=None, tuned=None, cluster=None):
    ok = data[data.status == "ok"]
    summary = ok.groupby("copies", as_index=False).agg(
        seconds=("wall_seconds", "median"), minimum=("wall_seconds", "min"),
        maximum=("wall_seconds", "max"), input_rows=("input_rows", "first"),
        input_bytes=("input_bytes", "first"), peak_rss_gib=("peak_process_tree_rss_gib", "max"),
        completed=("status", "count"))
    summary["error_plus"] = summary.maximum - summary.seconds
    summary["error_minus"] = summary.seconds - summary.minimum
    summary["host"] = "Mac · DuckDB, 2 threads"
    if windows is not None:
        windows = windows.rename(columns={"median_seconds": "seconds", "min_seconds": "minimum",
                                          "max_seconds": "maximum", "max_rss_gib": "peak_rss_gib"}).copy()
        windows["error_plus"] = windows.maximum - windows.seconds
        windows["error_minus"] = windows.seconds - windows.minimum
        windows["host"] = "Windows · DuckDB, 2 threads"
        summary = pd.concat([summary, windows[summary.columns]], ignore_index=True)
    if tuned is not None:
        ok_tuned = tuned[tuned.status == "ok"]
        tuned_summary = ok_tuned.groupby(["duckdb_threads", "copies"], as_index=False).agg(
            seconds=("wall_seconds", "median"), minimum=("wall_seconds", "min"),
            maximum=("wall_seconds", "max"), input_rows=("input_rows", "first"),
            input_bytes=("input_bytes", "first"),
            peak_rss_gib=("peak_process_tree_rss_gib", "max"),
            completed=("status", "count"))
        tuned_summary["error_plus"] = tuned_summary.maximum - tuned_summary.seconds
        tuned_summary["error_minus"] = tuned_summary.seconds - tuned_summary.minimum
        tuned_summary["host"] = tuned_summary.duckdb_threads.map(lambda n: f"Mac · DuckDB, {n} threads")
        summary = pd.concat([summary, tuned_summary[summary.columns]], ignore_index=True)
    if cluster is not None:
        valid = cluster[cluster.status == "ok"]
        if not valid.empty:
            cluster_summary = valid.groupby("copies", as_index=False).agg(
                seconds=("wall_seconds", "median"), minimum=("wall_seconds", "min"),
                maximum=("wall_seconds", "max"), input_rows=("input_rows", "first"),
                input_bytes=("input_bytes", "first"),
                peak_rss_gib=("peak_driver_tree_rss_gib", "max"),
                completed=("status", "count"))
            cluster_summary["error_plus"] = cluster_summary.maximum - cluster_summary.seconds
            cluster_summary["error_minus"] = cluster_summary.seconds - cluster_summary.minimum
            cluster_summary["host"] = "Mac + Windows · Spark cluster"
            summary = pd.concat([summary, cluster_summary[summary.columns]], ignore_index=True)
    figure = px.line(summary, x="copies", y="seconds", markers=True,
                     color="host",
                     error_y="error_plus", error_y_minus="error_minus",
                     hover_data=["input_rows", "input_bytes", "completed"],
                     title="Engine time on materialized, time-shifted load-test copies",
                     labels={"copies": "Copies of the 58-day snapshot", "seconds": "Total runtime (seconds)", "host": "Machine"})
    figure.add_hline(y=60, line_dash="dot", line_color="#64748b",
                     annotation_text="Proposed 60 s target", annotation_position="top left")
    figure.update_xaxes(tickvals=sorted(summary.copies.unique()))
    figure.update_yaxes(rangemode="tozero")
    return style_figure(figure), summary


def render():
    st.header("V9 · Choose the engine for hourly log refreshes")
    st.caption("For data and SIEM engineers · Decide whether one host still meets the refresh need or a physical Spark cluster is warranted.")
    try:
        data = tv2_data.load("scaling_results.parquet")
        meta = tv2_data.metadata("scaling_metadata.json")
    except FileNotFoundError:
        st.info("Measured V9 results are missing. Prepare the TV2 data package before opening this view.")
        return

    def optional_table(name):
        try:
            return tv2_data.load(name)
        except FileNotFoundError:
            return None

    scaled = optional_table("scale_results.parquet")
    tuned = optional_table("tuned_scale_results.parquet")
    cluster = optional_table("spark_cluster_results.parquet")
    three = optional_table("three_config_results.parquet")
    windows = optional_table("windows_scale_summary.parquet")
    concurrent = optional_table("capacity_results.parquet")
    real_duck = data[(data.engine == "duckdb") & (data.days == 58) & (data.status == "ok")]

    if three is not None:
        st.subheader("How one-host and two-host runtimes change with load")
        trend, trend_summary = three_config_chart(three)
        st.plotly_chart(trend, width="stretch")
        at_32 = {label: frame.loc[32, "median"] for label, frame in trend_summary.items()}
        if all(pd.notna(seconds) for seconds in at_32.values()):
            duck, one, two = at_32.values()
            direction = "lower" if two < one else "higher"
            st.info(f"At 32×, one Mac took {duck:.1f} s with DuckDB and {one:.1f} s "
                    f"with Spark. Spark on two workers took {two:.1f} s, "
                    f"{abs(one - two) / one * 100:.0f}% {direction} than Spark on one worker. "
                    "This tests the value of adding a worker; no one-host capacity failure "
                    "has been inferred from a line crossing.")
        st.caption("Three correct fresh-process runs per point; markers are medians and whiskers "
                   "show the observed min–max range. Lines connect measured doubling levels only. "
                   "DuckDB used four threads and a 3 GiB memory limit on one Mac. Spark used four "
                   "executor cores and 3 GiB heap per worker in Standalone mode, with one or two "
                   "physical workers. Driver and worker overhead add to Spark's heap budget.")
        st.caption("The 2×–32× inputs repeat and time-shift the same 58-day observations. "
                   "Spark times exclude staging the mirrored data. The 1×, 16× and 32× "
                   "two-worker points come from an earlier session with the same worker settings.")

    chart, direct = (decision_chart(tuned, cluster)
                     if tuned is not None and cluster is not None else (None, None))
    if chart is not None:
        duck_16 = direct["One Mac · DuckDB, 8 threads"].loc[16, "median"]
        spark_16 = direct["Two hosts · Spark, 8 executor cores"].loc[16, "median"]
        duck_32 = direct["One Mac · DuckDB, 8 threads"].loc[32, "median"]
        spark_32 = direct["Two hosts · Spark, 8 executor cores"].loc[32, "median"]
        st.success("Decision for the measured V9 hourly query: keep DuckDB on one Mac. "
                   "The two-host Spark cluster was slower at the matched 16× and 32× loads.")
        c1, c2 = st.columns(2)
        c1.metric("32× · one Mac, DuckDB", f"{duck_32:.1f} s")
        c2.metric("32× · Mac + Windows, Spark", f"{spark_32:.1f} s")
        st.caption(f"Spark / DuckDB runtime: {spark_16 / duck_16:.1f}× at 16× and "
                   f"{spark_32 / duck_32:.1f}× at 32×. Each configuration completed three correct runs.")
        if windows is not None and 32 in windows.copies.values:
            win_32 = windows.loc[windows.copies == 32, "median_seconds"].iloc[0]
            st.caption(f"A different baseline gives a different answer: at 32× the cluster took "
                       f"{spark_32:.1f} s versus {win_32:.1f} s for Windows DuckDB limited to 2 threads. "
                       "The engine choice depends on the available host and resource budget.")
        st.subheader("The direct engine comparison")
        st.plotly_chart(chart, width="stretch")
        st.caption("Bar height = median total refresh time; whiskers = min–max across three runs. "
                   "The dotted 60 s line is a proposed comparison target, not a team-approved deadline.")
        st.caption(f"From 16× to 32×, DuckDB rose {duck_16:.1f} → {duck_32:.1f} s and Spark "
                   f"{spark_16:.1f} → {spark_32:.1f} s. The ratio narrowed, but the absolute gap "
                   f"grew {spark_16 - duck_16:.1f} → {spark_32 - duck_32:.1f} s. "
                   "Two measured larger load levels cannot predict a crossover beyond 32×.")
        st.warning("16× and 32× repeat and time-shift the same 58-day observations. "
                   "They test input volume, not additional independent LANL days. "
                   "The Spark times exclude staging byte-identical files on both hosts.")
    elif len(real_duck) == meta["repeats"]:
        st.success(f"On the real 58-day input, DuckDB completed {len(real_duck)}/{meta['repeats']} "
                   f"refreshes in a median {real_duck.wall_seconds.median():.1f} s on one host. "
                   "A physical-cluster crossover has not been measured.")
    else:
        st.warning("The measured real-data runs are incomplete; inspect their statuses below.")

    if concurrent is not None:
        chart, summary = capacity_chart(concurrent)
        st.subheader("Concurrent demand on the real 58-day input")
        st.caption("The x-axis counts refreshes started together against the same input. "
                   "The y-axis is completion time for the whole batch.")
        st.plotly_chart(chart, width="stretch")
        if 8 in summary.fanout.values:
            eight = summary.loc[summary.fanout == 8].iloc[0]
            st.caption(f"Eight simultaneous DuckDB refreshes finished in a median {eight.seconds:.1f} s "
                       f"across {int(eight.repeats)} correct batches.")

    st.subheader("When to reconsider Spark")
    st.info("No day-count threshold follows from these measurements. Agree on a refresh deadline "
            "and one-host RAM/disk budget; if tuned DuckDB misses them on the actual workload, "
            "remeasure both engines with the same input and include cluster staging and operating cost.")

    with st.expander("Original engine comparison · real day prefixes"):
        st.caption("Same real inputs and hourly query · pandas, DuckDB and Spark local[2] on one host. "
                   "This is separate from the two-host Spark experiment above.")
        outcomes = data.assign(completed=data.status.eq("ok")).groupby(
            ["engine", "days"], as_index=False).agg(
                completed=("completed", "sum"), attempted=("repeat", "count"))
        measures = {"Total process wall time": "wall_seconds",
                    "Read and aggregate after engine initialization": "query_seconds"}
        measure = st.selectbox("Timing measure", list(measures))
        st.plotly_chart(comparison(data, measures[measure]), width="stretch")
        st.caption("Points and min–max whiskers use completed runs only; the table shows attempted runs too.")
        st.dataframe(outcomes, hide_index=True)
        failed = data[data.status != "ok"]
        if not failed.empty:
            st.caption("Stopped or failed runs have no query completion time.")
            st.dataframe(failed[["engine", "days", "repeat", "status",
                                 "wall_seconds", "peak_process_tree_rss_gib"]],
                         hide_index=True)

    if scaled is not None:
        with st.expander("All load-test configurations · Mac, Windows and Spark"):
            chart, summary = load_chart(scaled, windows, tuned, cluster)
            st.plotly_chart(chart, width="stretch")
            st.dataframe(summary[["host", "copies", "seconds", "minimum",
                                  "maximum", "completed"]], hide_index=True)
            if windows is not None and cluster is not None:
                win = windows.set_index("copies").median_seconds
                spark = cluster[cluster.status == "ok"].groupby("copies").wall_seconds.median()
                if {16, 32}.issubset(win.index) and {16, 32}.issubset(spark.index):
                    st.info(f"At 16×, Windows DuckDB (2 threads) took {win[16]:.1f} s versus "
                            f"Spark on two hosts {spark[16]:.1f} s. At 32×, Spark took "
                            f"{spark[32]:.1f} s versus Windows DuckDB {win[32]:.1f} s. "
                            "The crossing of the drawn lines between 16× and 32× is not a "
                            "measured crossover point. Spark used two hosts and eight executor "
                            "cores; Windows DuckDB was limited to two threads.")
            st.caption("Lines join measured configurations for visual comparison; they are not "
                       "interpolated performance forecasts. Windows DuckDB used slightly different "
                       "Parquet bytes. Spark memory figures cover the Mac driver only, so total "
                       "cluster RAM is not compared with single-host RSS.")

    with st.expander("Measurement scope and validity"):
        st.write({k: meta[k] for k in ["versions", "cache", "storage", "memory", "query"]})
        if concurrent is not None:
            st.caption("Concurrency: fresh DuckDB process per job; full output hash checked.")
        if cluster is not None:
            valid = cluster[cluster.status == "ok"]
            st.caption(f"Physical Spark cluster: {len(valid)}/{len(cluster)} correct runs; "
                       "successful tasks on both worker hosts and zero failed tasks in each valid run. "
                       "OS cache was not cleared. Staging and duplicate storage are excluded from timings.")
        if scaled is not None:
            st.caption("Synthetic scale test: only the query columns were copied; "
                       "58 days of source observations are repeated and shifted in time.")
