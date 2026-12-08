"""Shared Plotly appearance for dashboard views."""

import plotly.graph_objects as go

BLUE = "#2563eb"
TEAL = "#0f766e"
AMBER = "#b45309"


def style_figure(figure: go.Figure) -> go.Figure:
    """Apply the shared, light-background theme to a Plotly figure in place."""
    figure.update_layout(
        template="plotly_white",
        font={"family": "Arial, sans-serif", "size": 13, "color": "#172033"},
        colorway=[BLUE, TEAL, AMBER, "#7c3aed"],
        margin={"l": 20, "r": 20, "t": 55, "b": 20},
        hovermode="closest",
        legend={"orientation": "h", "y": -0.2},
    )
    return figure
