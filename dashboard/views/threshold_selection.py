"""V7 · Threshold selection (TV4 b7): alert budget vs red team recall curve with ML overlay hook.

Provides build_v7_figure(..., extra_curves=None) so TV6 b6 can overlay Isolation Forest
curves (with/without proc) onto the exact same axes and budget grid.

Standalone run:
    streamlit run dashboard/views/threshold_selection.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard.ui import view_header

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Use TV5's shared style.py when merged, with identical fallback for standalone hung-dev runs
try:
    from dashboard.style import AMBER, BLUE, TEAL, style_figure  # type: ignore
except ImportError:
    BLUE = "#59adff"
    TEAL = "#2dd4bf"
    AMBER = "#fbbf60"

    def style_figure(figure: go.Figure) -> go.Figure:  # type: ignore[no-redef]
        figure.update_layout(
            template="plotly_dark",
            font={"family": "Arial, sans-serif", "size": 13, "color": "#e6edf7"},
            colorway=[BLUE, TEAL, AMBER, "#b79aff"],
            margin={"l": 20, "r": 20, "t": 55, "b": 20},
            hovermode="closest",
            legend={"orientation": "h", "y": -0.2},
        )
        return figure

PURPLE = "#b79aff"
TEAL_SERIES = "#0d9488"  # TV5's TEAL fails the chroma floor as a line colour; this step passes the palette check
INK = "#e6edf7"
MUTED = "#93a4bc"
GRID_GRAY = "#9ca3af"

METHOD_STYLES: dict[str, dict[str, object]] = {
    "full": {"label": "Full", "color": BLUE, "dash": "solid", "width": 2.0},
    "no_ntlm": {"label": "No-NTLM (bias control)", "color": AMBER, "dash": "dash", "width": 2.0},
    "no_offhours": {"label": "No-OffHours", "color": TEAL_SERIES, "dash": "dot", "width": 2.0},
    "no_srchost": {"label": "No-SrcHost", "color": PURPLE, "dash": "dashdot", "width": 2.0},
}
METHOD_ORDER = ("full", "no_ntlm", "no_offhours", "no_srchost")
MAIN_TAG, BASELINE_TAG = "post_review", "pre_review"
EXPORT_CONFIG = {"toImageButtonOptions": {"format": "png", "scale": 3, "filename": "v7_threshold"}, "displaylogo": False}
FOOTNOTE = (
    "Budget B sets each day's threshold X_d from the 7 previous days only; a red team user-day counts as caught "
    "only if an hour at or after its first red team event crosses X_d. "
    "Evaluated on days 4–30 (days 1–3 are warm-up); quiet period days 31–58. "
    "Red team labels are incomplete, so precision is a lower bound."
)


def pick_tag(curves_df: pd.DataFrame, tag: str) -> pd.DataFrame:
    """Rows for one pipeline stage; curves without run_tag (tests, TV6 overlays) are returned as-is."""
    if "run_tag" not in curves_df.columns:
        return curves_df
    return curves_df[curves_df["run_tag"] == tag]


def main_tag(curves_df: pd.DataFrame) -> str:
    """post_review once b5 rules have run, else pre_review."""
    if "run_tag" in curves_df.columns and (curves_df["run_tag"] == MAIN_TAG).any():
        return MAIN_TAG
    return BASELINE_TAG


def _row_at(df: pd.DataFrame, method: str, budget: int) -> pd.Series | None:
    sel = df[(df["method"] == method) & (df["target_budget"] == budget)]
    return None if sel.empty else sel.iloc[0]


def build_v7_figure(
    curves_df: pd.DataFrame,
    selected_budget: int = 20,
    metric: str = "recall_event",
    methods_to_show: tuple[str, ...] = ("full", "no_ntlm"),
    extra_curves: dict[str, pd.DataFrame] | None = None,
    log_x: bool = False,
    r1: dict | None = None,
    baseline_df: pd.DataFrame | None = None,
) -> go.Figure:
    """Build the V7 alert-budget vs recall Plotly figure.

    curves_df: one stage's curves (use pick_tag). baseline_df: optional pre-review curves, drawn as a grey Full line.
    r1: floor_rules_user_day["R1"] from eval_q6_summary.json, drawn as a point (same user-day unit as the curves).

    TV6 b6 integration hook:
        Pass extra_curves={"Isolation Forest (no proc)": df1, "Isolation Forest (+ proc)": df2}
        where each DataFrame has columns ['alerts_per_day_eval', 'recall_user_day', 'recall_event'].
    """
    unit = "events (of 724)" if metric == "recall_event" else "user-days (of 175)"
    def ax_x(v: float) -> float:  # Plotly wants log10(x) for annotations on a log axis (shapes take data x)
        return float(np.log10(v)) if log_x else float(v)

    fig = go.Figure()
    fig.add_vrect(x0=10, x1=25, fillcolor=GRID_GRAY, opacity=0.12, line_width=0,
                  annotation_text="SOC target 10–25/day", annotation_position="top left",
                  annotation_font={"size": 11, "color": MUTED})

    hover = (
        "<b>%{fullData.name}</b><br>Alerts/day (days 4–30): %{x:.1f}<br>Caught: %{y:.1f}%<br>"
        "Median X_d: %{customdata[0]:.2f}<br>Quiet days 31–58: %{customdata[1]:.2f}/day<br>"
        "Median latency: %{customdata[2]:.0f} min<extra></extra>"
    )
    cd_cols = ["threshold", "alerts_per_day_quiet", "median_latency_min"]
    ends: list[tuple[float, float, str]] = []  # direct labels at line ends

    if baseline_df is not None and not baseline_df.empty:
        b = baseline_df[baseline_df["method"] == "full"].sort_values("alerts_per_day_eval")
        if not b.empty:
            fig.add_trace(go.Scatter(
                x=b["alerts_per_day_eval"], y=b[metric] * 100.0, mode="lines", name="Full · before review",
                line={"color": GRID_GRAY, "dash": "dot", "width": 2.0},
                customdata=b[cd_cols].to_numpy(), hovertemplate=hover,
            ))
            ends.append((float(b["alerts_per_day_eval"].iloc[-1]), float(b[metric].iloc[-1] * 100.0), "Full · before review"))

    for m in methods_to_show:
        sub = curves_df[curves_df["method"] == m].sort_values("alerts_per_day_eval")
        if sub.empty:
            continue
        cfg = METHOD_STYLES.get(m, {"label": m, "color": BLUE, "dash": "solid", "width": 2.0})
        fig.add_trace(go.Scatter(
            x=sub["alerts_per_day_eval"], y=sub[metric] * 100.0, mode="lines", name=str(cfg["label"]),
            line={"color": str(cfg["color"]), "dash": str(cfg["dash"]), "width": float(cfg["width"])},
            customdata=sub[cd_cols].to_numpy(), hovertemplate=hover,
        ))
        ends.append((float(sub["alerts_per_day_eval"].iloc[-1]), float(sub[metric].iloc[-1] * 100.0), str(cfg["label"])))

    if extra_curves:
        ml_palette = ["#db2777", "#0284c7", "#65a30d"]
        for i, (curve_name, df_ml) in enumerate(extra_curves.items()):
            if df_ml is None or df_ml.empty or metric not in df_ml.columns:
                continue
            sub_ml = df_ml.sort_values("alerts_per_day_eval")
            fig.add_trace(go.Scatter(
                x=sub_ml["alerts_per_day_eval"], y=sub_ml[metric] * 100.0, mode="lines+markers", name=curve_name,
                line={"color": ml_palette[i % len(ml_palette)], "dash": "longdash", "width": 2.0},
                marker={"size": 8, "symbol": "diamond"},
            ))
            ends.append((float(sub_ml["alerts_per_day_eval"].iloc[-1]), float(sub_ml[metric].iloc[-1] * 100.0), curve_name))

    # Nudge end labels apart so lines that finish close together stay readable
    ends.sort(key=lambda e: e[1])
    last_y = -1e9
    for x, y, text in ends:
        y_lab = max(y, last_y + 4.0)
        last_y = y_lab
        fig.add_annotation(x=ax_x(x), y=y_lab, text=text, xanchor="left", xshift=6, showarrow=False,
                           font={"size": 11, "color": INK})

    sel = _row_at(curves_df, "full", selected_budget)
    if sel is not None:
        fig.add_trace(go.Scatter(
            x=[sel["alerts_per_day_eval"]], y=[sel[metric] * 100.0], mode="markers", showlegend=False,
            name=f"Selected ({selected_budget}/day)",
            marker={"size": 12, "color": BLUE, "line": {"width": 2, "color": "white"}},
            hovertemplate=f"Selected budget: {selected_budget}/day<br>Caught: %{{y:.1f}}%<extra></extra>",
        ))

    if r1:
        r1_x, r1_y = float(r1["alerts_per_day_eval"]), float(r1[metric]) * 100.0
        fig.add_trace(go.Scatter(
            x=[r1_x], y=[r1_y], mode="markers", name="R1 floor rule", showlegend=False,
            marker={"size": 11, "symbol": "x", "color": INK, "line": {"width": 2, "color": "white"}},
            hovertemplate=(f"<b>R1: {r1.get('label', 'new edge + NTLM')}</b><br>Alerts/day: %{{x:.1f}}<br>"
                           f"Caught: %{{y:.1f}}%<br>Quiet days 31–58: {float(r1['alerts_per_day_quiet']):.1f}/day<extra></extra>"),
        ))
        fig.add_annotation(x=ax_x(r1_x), y=r1_y, text=f"R1 floor: {r1_x:.0f}/day", showarrow=True, arrowhead=0,
                           ax=0, ay=-26, font={"size": 11, "color": INK})

    title = f"Alert budget vs red team {unit} caught (days 4–30)"
    if sel is not None:
        title = f"Full score catches {sel[metric] * 100.0:.0f}% of red team {unit} at {selected_budget} alerts/day"
        if r1:
            ratio = float(r1["alerts_per_day_eval"]) / float(sel["alerts_per_day_eval"])
            title += (f"<br><sup>R1 floor: {r1_y:.0f}% at {r1_x:.0f}/day ({ratio:.0f}× more alerts) · "
                      f"Full at the same {r1_x:.0f}/day: {full_at(curves_df, r1_x, metric) * 100.0:.0f}%</sup>")
    style_figure(fig)
    fig.update_layout(
        title=title,
        xaxis_title="Average alerts per day (days 4–30)",
        yaxis_title=f"% red team {unit} caught",
        xaxis_type="log" if log_x else "linear",
        xaxis_range=[0, np.log10(300)] if log_x else [0, 300],
        yaxis={"range": [0, 102]},
        hovermode="closest",
        margin={"l": 20, "r": 150, "t": 80, "b": 130},
        legend={"orientation": "h", "y": -0.14},
    )
    fig.add_annotation(text=FOOTNOTE, xref="paper", yref="paper", x=0, y=-0.24, xanchor="left", yanchor="top",
                       showarrow=False, font={"size": 10, "color": MUTED})
    return fig


def full_at(curves_df: pd.DataFrame, alerts_per_day: float, metric: str) -> float:
    """Full-score recall interpolated at a given alerts/day, to compare with a floor rule at its own budget."""
    f = curves_df[curves_df["method"] == "full"].sort_values("alerts_per_day_eval")
    return float(np.interp(alerts_per_day, f["alerts_per_day_eval"], f[metric]))


def build_ablation_bar(
    curves_df: pd.DataFrame, selected_budget: int, metric: str, baseline_df: pd.DataFrame | None = None
) -> go.Figure:
    """One bar per scoring variant at the selected budget, plus Full before review in grey when given."""
    labels, values, colors = [], [], []
    base = _row_at(baseline_df, "full", selected_budget) if baseline_df is not None and not baseline_df.empty else None
    if base is not None:
        labels.append("Full · before review"); values.append(float(base[metric])); colors.append(GRID_GRAY)
    for m in METHOD_ORDER:
        row = _row_at(curves_df, m, selected_budget)
        if row is not None:
            labels.append(str(METHOD_STYLES[m]["label"])); values.append(float(row[metric])); colors.append(str(METHOD_STYLES[m]["color"]))

    fig = go.Figure(go.Bar(
        x=labels, y=[v * 100.0 for v in values], marker={"color": colors, "line": {"width": 2, "color": "white"}},
        text=[f"{v * 100.0:.1f}%" for v in values], textposition="outside", textfont={"color": INK},
        hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
    ))
    style_figure(fig)
    fig.update_layout(
        title=_ablation_title(curves_df, selected_budget, metric),
        yaxis_title="% red team caught",
        yaxis={"range": [0, min(105, max(50, max(values, default=0) * 100.0 + 18))]},
        showlegend=False,
    )
    return fig


def _ablation_title(curves_df: pd.DataFrame, budget: int, metric: str) -> str:
    """Name the feature group whose removal costs the most recall at this budget."""
    full = _row_at(curves_df, "full", budget)
    drops = {m: float(full[metric] - r[metric]) for m in METHOD_ORDER[1:]
             if full is not None and (r := _row_at(curves_df, m, budget)) is not None}
    if not drops:
        return f"Ablation at {budget} alerts/day"
    worst = max(drops, key=drops.get)
    return (f"At {budget} alerts/day, dropping {METHOD_STYLES[worst]['label'].split(' ')[0].removeprefix('No-')} "
            f"features costs the most: {drops[worst] * 100.0:.1f} pts")


def _resolve_tv4_dir() -> Path | None:
    env_out = os.environ.get("LANL_OUT")
    if not env_out:
        return None
    p = Path(env_out) / "tv4"
    return p if p.is_dir() else None


@st.cache_data(show_spinner=False)
def load_eval_data(tv4_dir_str: str) -> tuple[pd.DataFrame, dict[str, dict]]:
    """Curves for every run_tag and the summary JSON of each stage, keyed by run_tag."""
    tv4_dir = Path(tv4_dir_str)
    curves_p = tv4_dir / "eval_q6_curves.parquet"
    curves = pd.read_parquet(curves_p) if curves_p.is_file() else pd.DataFrame()
    summaries = {}
    for p in sorted(tv4_dir.glob("eval_q6_summary*.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        summaries[s.get("run_tag", BASELINE_TAG)] = s
    return curves, summaries


def prepare_eval_curves(curves: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Adapt older Q6 exports without inventing missing evaluation statistics."""
    required = ("method", "target_budget", "threshold", "alerts_per_day_eval",
                "alerts_per_day_quiet", "recall_user_day", "recall_event")
    missing = [column for column in required if column not in curves.columns]
    if missing:
        raise ValueError(f"Evaluation curves lack required columns: {', '.join(missing)}")
    curves = curves.copy()
    notes = []
    if "median_latency_min" not in curves.columns:
        curves["median_latency_min"] = (curves["median_latency_hours"] * 60.0
                                        if "median_latency_hours" in curves.columns else np.nan)
        notes.append("Latency uses the older hour-resolution export." if "median_latency_hours" in curves.columns
                     else "Detection latency is unavailable in this export.")
    if "iqr_latency_min" not in curves.columns:
        curves["iqr_latency_min"] = (curves["iqr_latency_hours"] * 60.0
                                     if "iqr_latency_hours" in curves.columns else np.nan)
    if not {"threshold_min", "threshold_max"} <= set(curves.columns):
        notes.append("The daily threshold range is unavailable in this export; only its median is shown.")
    if "n_early_only" not in curves.columns:
        notes.append("The count of alerts raised only before an attack is unavailable in this export.")
    return curves, notes


def render(extra_curves: dict[str, pd.DataFrame] | None = None) -> None:
    view_header("V7")

    tv4_dir = _resolve_tv4_dir()
    if tv4_dir is None:
        st.info("Set the `LANL_OUT` environment variable to the LANL Parquet folder containing `tv4/` outputs.")
        return

    all_curves, summaries = load_eval_data(str(tv4_dir))
    if all_curves.empty:
        st.info(f"Missing `eval_q6_curves.parquet` in `{tv4_dir}`. Run `analysis/evaluate_q6.py` first.")
        return
    try:
        all_curves, schema_notes = prepare_eval_curves(all_curves)
    except ValueError as exc:
        st.error(f"Cannot display evaluation curves: {exc}")
        return
    if schema_notes:
        st.warning("The local Q6 export uses an older schema. " + " ".join(schema_notes))
    tag = main_tag(all_curves)
    curves_df = pick_tag(all_curves, tag)
    baseline_df = pick_tag(all_curves, BASELINE_TAG) if tag != BASELINE_TAG else None
    summary = summaries.get(tag, {})
    r1 = summary.get("floor_rules_user_day", {}).get("R1")
    st.caption(
        f"Stage: **{tag.replace('_', '-')}** scores"
        + (" (b5 review rules applied; grey line = before review)" if baseline_df is not None else "")
    )

    budgets = sorted(curves_df["target_budget"].unique().tolist())
    default_idx = budgets.index(20) if 20 in budgets else len(budgets) // 2

    c1, c2, c3, c4 = st.columns([2.2, 2.0, 1.8, 1.2])
    with c1:
        selected_budget = st.select_slider(
            "Target alert budget / day", options=budgets, value=budgets[default_idx], key="v7_budget_slider"
        )
    with c2:
        unit_label = st.radio(
            "Recall unit", ["Red team events (724)", "Red team user-days (175)"], horizontal=True, key="v7_recall_unit"
        )
    with c3:
        show_ablations = st.checkbox("Show No-OffHours & No-SrcHost curves", value=False, key="v7_show_abl")
        show_pre = st.checkbox("Show pre-review curve", value=True, key="v7_show_pre", disabled=baseline_df is None)
    with c4:
        log_x = st.checkbox("Log X-axis", value=False, key="v7_log_x")

    metric = "recall_event" if "events" in unit_label else "recall_user_day"
    methods_to_show = METHOD_ORDER if show_ablations else ("full", "no_ntlm")

    sel_full = _row_at(curves_df, "full", int(selected_budget))
    sel_nontlm = _row_at(curves_df, "no_ntlm", int(selected_budget))
    if sel_full is None:
        st.error("No Full-score curve exists for the selected alert budget.")
        return
    k1, k2, k3, k4 = st.columns(4)
    threshold_detail = f"X_d median {sel_full['threshold']:.2f}"
    if {"threshold_min", "threshold_max"} <= set(curves_df.columns):
        threshold_detail += f" (range {sel_full['threshold_min']:.2f}–{sel_full['threshold_max']:.2f})"
    k1.metric("Alerts/day (days 4–30)", f"{sel_full['alerts_per_day_eval']:.1f}",
              threshold_detail, delta_color="off")
    recall_detail = f"No-NTLM: {sel_nontlm[metric] * 100.0:.1f}%" if sel_nontlm is not None else ""
    if "n_early_only" in curves_df.columns and pd.notna(sel_full["n_early_only"]):
        recall_detail += f" · alerted only before the attack: {int(sel_full['n_early_only'])} user-days (not counted)"
    k2.metric("Red team caught (Full)",
              f"{sel_full['recall_user_day'] * 100.0:.1f}% user-days | {sel_full['recall_event'] * 100.0:.1f}% events",
              recall_detail, delta_color="off")
    lat_val, iqr_val = sel_full["median_latency_min"], sel_full["iqr_latency_min"]
    k3.metric("Median detection latency", f"{lat_val:.0f} min" if pd.notna(lat_val) else "N/A",
              f"IQR: {iqr_val:.0f} min (first red team event → end of alert hour)" if pd.notna(iqr_val) else "",
              delta_color="off")
    k4.metric("Quiet days 31–58 FP/day", f"{sel_full['alerts_per_day_quiet']:.2f}",
              f"R1 floor: {float(r1['alerts_per_day_quiet']):.1f}/day" if r1 else "", delta_color="off")

    fig_main = build_v7_figure(
        curves_df, selected_budget=int(selected_budget), metric=metric, methods_to_show=methods_to_show,
        extra_curves=extra_curves, log_x=log_x, r1=r1, baseline_df=baseline_df if show_pre else None,
    )
    tradeoff_tab, attribution_tab = st.tabs(["Budget vs detection", "Feature contribution"])
    with tradeoff_tab:
        st.plotly_chart(fig_main, width="stretch", config=EXPORT_CONFIG,
                        alt="Detection recall and alert volume across target budgets and scoring methods")

    with attribution_tab:
        fig_bar = build_ablation_bar(curves_df, selected_budget=int(selected_budget), metric=metric, baseline_df=baseline_df)
        st.plotly_chart(fig_bar, width="stretch", alt="Recall comparison across scoring feature groups",
                        config={**EXPORT_CONFIG, "toImageButtonOptions": {
                            **EXPORT_CONFIG["toImageButtonOptions"], "filename": "v7_ablation"}})

    if r1:
        r1_x = float(r1["alerts_per_day_eval"])
        ud, ev = (full_at(curves_df, r1_x, m) * 100.0 for m in ("recall_user_day", "recall_event"))
        text = (f"**Same-budget check against the floor.** At R1's own {r1_x:.0f} alerts/day, Full catches "
                f"{ud:.1f}% user-days / {ev:.1f}% events vs R1 {float(r1['recall_user_day']) * 100.0:.1f}% / "
                f"{float(r1['recall_event']) * 100.0:.1f}%: the score does **not** beat R1 at R1's volume. "
                "Its value is at low budgets (about 10–50/day), which a fixed rule like R1 cannot be turned down to.")
        r0 = summary.get("floor_rules_user_day", {}).get("R0")
        if r0:
            text += (f" R1 needs NTLM, so the No-NTLM curve is compared with R0 (every new edge): "
                     f"{float(r0['alerts_per_day_eval']):.0f}/day, {float(r0['recall_user_day']) * 100.0:.1f}% user-days / "
                     f"{float(r0['recall_event']) * 100.0:.1f}% events.")
        st.info(text)

    with st.expander("Table view"):
        cols = ["method", "target_budget", "threshold", "threshold_min", "threshold_max", "alerts_per_day_eval",
                "alerts_per_day_quiet", "recall_user_day", "recall_event", "n_early_only",
                "median_latency_min", "iqr_latency_min"]
        st.dataframe(curves_df[[c for c in cols if c in curves_df.columns]], width="stretch", hide_index=True,
                     alt="Evaluation curves by scoring method and target alert budget")

    st.caption(
        "Limitations: all 735 matched red team steps use NTLM (vs 3% of normal logons), so always read the dashed "
        "No-NTLM curve next to Full. Labels are incomplete (C17693 touched 243 unlabelled hosts), "
        "so precision against labels is a lower bound. R1 is counted in the same user-day unit as the curves."
    )


if __name__ == "__main__":
    st.set_page_config(page_title="V7 · Threshold selection", layout="wide")
    render()
