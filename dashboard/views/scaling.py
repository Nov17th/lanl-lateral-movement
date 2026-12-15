"""V9: measured three-engine size scaling with visible resource-limit outcomes."""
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


def render():
    st.header("V9 · Data-size scaling")
    st.markdown("**User:** data/SIEM engineer · **Question:** Which engine handles growing log volume? · **Decision:** Choose an engine for the runtime and memory budget.")
    try:
        data = tv2_data.load("scaling_results.parquet")
        meta = tv2_data.metadata("scaling_metadata.json")
    except FileNotFoundError:
        st.info("Measured benchmark results are missing. This view will be available after the experiment completes.")
        return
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
    st.dataframe(data[["engine", "days", "repeat", "status", "wall_seconds", "query_seconds", "peak_process_tree_rss_gib", "input_rows", "input_bytes"]], hide_index=True)
    st.info("Measured on one laptop with Spark local[2]. Results support engine choice for this configuration; they do not measure the benefit of adding physical cluster hosts.")
    with st.expander("Measurement conditions and versions"):
        st.write({k: meta[k] for k in ["versions", "cache", "storage", "memory", "query"]})
