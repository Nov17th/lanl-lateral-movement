"""Shared dark visual language for every analytical workspace."""

import plotly.graph_objects as go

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
    """Apply dark chart surfaces while retaining each view's semantics."""
    figure.update_layout(
        template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL,
        font={"family": "Inter, Segoe UI, sans-serif", "size": 13, "color": INK},
        colorway=[BLUE, TEAL, AMBER, PURPLE, "#fb7185"],
        margin={"l": 20, "r": 20, "t": 55, "b": 20},
        hovermode="closest",
        hoverlabel={"bgcolor": "#1a2b43", "font_color": INK, "bordercolor": "#3c5876"},
        legend={"orientation": "h", "y": -0.2, "font_color": MUTED},
        title={"font": {"size": 17, "color": INK}},
    )
    figure.update_xaxes(gridcolor=GRID, zerolinecolor=GRID, tickfont_color=MUTED)
    figure.update_yaxes(gridcolor=GRID, zerolinecolor=GRID, tickfont_color=MUTED)
    return figure
