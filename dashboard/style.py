"""Shared visual language following the current browser's appearance."""

import plotly.graph_objects as go
from dashboard.appearance import RESTORED, mode, palette, presentation, themed_figure

BLUE = "#59adff"
TEAL = "#2dd4bf"
AMBER = "#fbbf60"
PURPLE = "#b79aff"
INK = "#e6edf7"
MUTED = "#93a4bc"
PANEL = "#101b2d"
GRID = "#223148"
HEATMAP = [[0, "#14243b"], [0.3, "#1c5278"], [0.65, "#258eac"], [1, "#5eead4"]]


def style_figure(figure: go.Figure) -> go.Figure:
    """Apply theme-aware chart surfaces while retaining each view's semantics."""
    if presentation() == RESTORED:
        figure.update_layout(
            template="plotly_white",
            font={"family": "Arial, sans-serif", "size": 13, "color": "#172033"},
            colorway=["#2563eb", "#0f766e", "#b45309", "#7c3aed"],
            margin={"l": 20, "r": 20, "t": 55, "b": 20},
            hovermode="closest",
            legend={"orientation": "h", "y": -0.2},
        )
        return figure
    colors = palette()
    figure.update_layout(
        template="plotly_dark" if mode() == "dark" else "plotly_white",
        paper_bgcolor=colors["panel"], plot_bgcolor=colors["panel"],
        font={"family": "Inter, Segoe UI, sans-serif", "size": 13, "color": colors["text"]},
        colorway=[colors[key] for key in ("blue", "teal", "amber", "purple")],
        margin={"l": 20, "r": 20, "t": 55, "b": 20},
        hovermode="closest",
        hoverlabel={"bgcolor": colors["hover"], "font_color": colors["text"], "bordercolor": colors["border"]},
        legend={"orientation": "h", "y": -0.2, "font_color": colors["muted"]},
        title={"font": {"size": 17, "color": colors["text"]}},
    )
    figure.update_xaxes(gridcolor=colors["grid"], zerolinecolor=colors["grid"], tickfont_color=colors["muted"])
    figure.update_yaxes(gridcolor=colors["grid"], zerolinecolor=colors["grid"], tickfont_color=colors["muted"])
    if mode() == "light":
        adapted = themed_figure(figure)
        figure.update(adapted.to_plotly_json(), overwrite=True)
    return figure
