"""V9: engine choice from real data, concurrency and labelled load tests."""
import plotly.express as px
import pandas as pd
import streamlit as st

from dashboard.style import style_figure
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
                     title="Same 58-day snapshot · concurrent DuckDB refreshes",
                     labels={"fanout": "Concurrent refreshes", "seconds": "Batch completion time (seconds)"})
    figure.update_xaxes(tickvals=summary.fanout.tolist())
    return style_figure(figure), summary


def load_chart(data, windows=None, tuned=None, cluster=None):
    ok = data[data.status == "ok"]
    summary = ok.groupby("copies", as_index=False).agg(
        seconds=("wall_seconds", "median"), minimum=("wall_seconds", "min"),
        maximum=("wall_seconds", "max"), input_rows=("input_rows", "first"),
        input_bytes=("input_bytes", "first"), peak_rss_gib=("peak_process_tree_rss_gib", "max"),
        completed=("status", "count"))
    summary["error_plus"] = summary.maximum - summary.seconds
    summary["error_minus"] = summary.seconds - summary.minimum
    summary["host"] = "Mac · 2 threads"
    if windows is not None:
        windows = windows.rename(columns={"median_seconds": "seconds", "min_seconds": "minimum",
                                          "max_seconds": "maximum", "max_rss_gib": "peak_rss_gib"}).copy()
        windows["error_plus"] = windows.maximum - windows.seconds
        windows["error_minus"] = windows.seconds - windows.minimum
        windows["host"] = "Windows · 2 threads"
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
        tuned_summary["host"] = tuned_summary.duckdb_threads.map(lambda n: f"Mac · {n} threads")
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
                     hover_data=["input_rows", "input_bytes", "peak_rss_gib", "completed"],
                     title="Engine time on materialized, time-shifted load-test copies",
                     labels={"copies": "Copies of the 58-day snapshot", "seconds": "Total runtime (seconds)", "host": "Machine"})
    figure.add_hline(y=60, line_dash="dot", line_color="#64748b",
                     annotation_text="Proposed 60 s target", annotation_position="top left")
    figure.update_xaxes(tickvals=sorted(summary.copies.unique()))
    return style_figure(figure), summary


def render():
    st.header("V9 · Engine capacity")
    st.markdown("**User:** data/SIEM engineer · **Question:** Can one machine still refresh the hourly log aggregate as input and concurrent demand grow? · **Decision:** Keep DuckDB on one machine or evaluate a physical Spark cluster.")
    try:
        data = tv2_data.load("scaling_results.parquet")
        meta = tv2_data.metadata("scaling_metadata.json")
    except FileNotFoundError:
        st.info("Measured benchmark results are missing. This view will be available after the experiment completes.")
        return
    real_duck = data[(data.engine == "duckdb") & (data.days == 58) & (data.status == "ok")]
    if len(real_duck) == meta["repeats"]:
        st.success(f"Decision for the measured hourly workload: keep DuckDB on one machine. "
                   f"The real 58-day input completed {len(real_duck)}/{meta['repeats']} runs; "
                   f"median total runtime was {real_duck.wall_seconds.median():.1f} seconds. "
                   "A need for a physical Spark cluster has not been observed.")
    st.subheader("Real LANL day prefixes · engine comparison")
    st.caption(f"Same real inputs and workload · {meta['repeats']} runs per configuration · process-tree RSS stop threshold: {meta['rss_limit_gib']:g} GiB.")
    outcomes = data.assign(completed=data.status.eq("ok")).groupby(["engine", "days"], as_index=False).agg(
        completed=("completed", "sum"), attempted=("repeat", "count"))
    if (outcomes.completed < outcomes.attempted).any():
        st.caption("Chart points use completed runs only. Read them alongside the completion counts below; one completed run does not establish repeatable operation.")
    measures = {"Total process wall time": "wall_seconds",
                "Read and aggregate after engine initialization": "query_seconds"}
    measure = st.selectbox("Timing measure", list(measures))
    column = measures[measure]
    ok = data[data.status == "ok"]
    if not ok.empty:
        st.plotly_chart(comparison(data, column), width="stretch")
    st.dataframe(outcomes, hide_index=True)
    failed = data[data.status != "ok"]
    if not failed.empty:
        st.warning("Some runs reached a memory/time limit or failed. They are listed separately; their stop times are not query completion times.")
        st.dataframe(failed[["engine", "days", "repeat", "status", "wall_seconds", "peak_process_tree_rss_gib"]], hide_index=True)
    with st.expander("All original engine runs"):
        st.dataframe(data[["engine", "days", "repeat", "status", "wall_seconds", "query_seconds", "peak_process_tree_rss_gib", "input_rows", "input_bytes"]], hide_index=True)
    try:
        concurrent = tv2_data.load("capacity_results.parquet")
        capacity_meta = tv2_data.metadata("capacity_metadata.json")
    except FileNotFoundError:
        concurrent = None
    if concurrent is not None:
        st.subheader("Concurrent demand · real 58-day input")
        st.caption("Each refresh reads the same snapshot in a fresh process. The x-axis is simultaneous jobs, not more data.")
        chart, summary = capacity_chart(concurrent)
        st.plotly_chart(chart, width="stretch")
        st.dataframe(summary[["fanout", "seconds", "minimum", "maximum", "peak_rss_gib", "repeats"]], hide_index=True)
        st.caption(f"{capacity_meta['repeats']} batches per setting; every worker result was checked against the original hourly aggregate. "
                   f"Batch stop threshold: {capacity_meta['rss_limit_gib']:g} GiB sampled process-tree RSS.")
    try:
        scaled = tv2_data.load("scale_results.parquet")
        scale_meta = tv2_data.metadata("scale_metadata.json")
    except FileNotFoundError:
        scaled = None
    if scaled is not None:
        st.subheader("Growing input · labelled load test")
        st.warning("The 2×–32× inputs repeat and time-shift the same LANL observations. They are materialized load-test copies, not new independent days or future-log forecasts. Only the query columns were copied.")
        st.caption("The 60-second line is a proposed experiment target. The team has not yet agreed on an operational refresh deadline.")
        try:
            windows = tv2_data.load("windows_scale_summary.parquet")
        except FileNotFoundError:
            windows = None
        try:
            tuned = tv2_data.load("tuned_scale_results.parquet")
        except FileNotFoundError:
            tuned = None
        try:
            cluster = tv2_data.load("spark_cluster_results.parquet")
        except FileNotFoundError:
            cluster = None
        chart, summary = load_chart(scaled, windows, tuned, cluster)
        st.plotly_chart(chart, width="stretch")
        st.dataframe(summary[["host", "copies", "input_rows", "input_bytes", "seconds", "minimum", "maximum", "peak_rss_gib", "completed"]], hide_index=True)
        st.caption(f"Mac: {scale_meta['repeats']} fresh-process runs per load level; full result hash checked for every run. "
                   f"Stop threshold: {scale_meta['rss_limit_gib']:g} GiB sampled process-tree RSS.")
        if windows is not None:
            st.caption("Windows: 3/3 successful runs at each displayed level, with matching output hashes, as reported by the Windows benchmark session on 17 Dec 2026. Windows per-run files remain on that host; this view uses its reported summary. OS cache was not controlled on either machine.")
        if tuned is not None:
            st.caption("Mac tuning: 3/3 correct fresh-process runs at both 16× and 32× for each of 4 and 8 DuckDB threads, with a 4 GiB DuckDB memory limit. Other workload and validation settings match the Mac 2-thread test.")
        if cluster is not None:
            valid = cluster[cluster.status == "ok"]
            st.caption(f"Physical Spark cluster: {len(valid)}/{len(cluster)} correct runs with successful tasks on both the Mac and Windows workers and zero failed tasks. Identical projected Parquet was staged on both hosts before timing; staging and duplicate storage are excluded from runtime. Spark RSS shown above covers only the Mac driver process tree, not worker JVMs. OS cache was not cleared.")
    if scaled is not None and cluster is not None:
        cluster_32 = cluster[(cluster.copies == 32) & (cluster.status == "ok")]
        duck_32 = tuned[(tuned.copies == 32) & (tuned.duckdb_threads == 8) &
                        (tuned.status == "ok")] if tuned is not None else pd.DataFrame()
        if len(cluster_32) == 3 and len(duck_32) == 3:
            st.info(f"At 32×, the physical Spark cluster took a median {cluster_32.wall_seconds.median():.1f} s; "
                    f"one Mac with 8-thread DuckDB took {duck_32.wall_seconds.median():.1f} s. "
                    "No Spark crossover was observed through 32× for this hourly query. "
                    "The 60-second line is an illustrative target, not an agreed requirement.")
        else:
            st.info("Compare the physical cluster with tuned single-host DuckDB at the same load. Choose a cluster only if it repeatedly meets an agreed deadline or resource limit that one host cannot meet, accounting for staging and operating cost. The 60-second line is illustrative.")
    else:
        st.info("Spark was measured only in local[2] mode on one laptop. No physical cluster benefit or crossover point has been measured. Reconsider a cluster when this workload exceeds an agreed refresh deadline or one-machine resource budget, then test it on separate hosts.")
    with st.expander("Measurement conditions and versions"):
        st.write({k: meta[k] for k in ["versions", "cache", "storage", "memory", "query"]})
        if concurrent is not None:
            st.write({k: capacity_meta[k] for k in ["scope", "cache", "memory"]})
        if scaled is not None:
            st.write({k: scale_meta[k] for k in ["scope", "method", "caveat", "projected_columns", "cache", "memory"]})
            if windows is not None:
                try:
                    st.write(tv2_data.metadata("windows_scale_metadata.json"))
                except FileNotFoundError:
                    pass
