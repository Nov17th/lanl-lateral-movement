"""Page text shared by V6 and the V4 process tab: a chart's title and subtitle, and coloured keys written into
sentences."""
from __future__ import annotations
from dashboard.appearance import themed_text

INK, MUTED = "#e6edf7", "#a4b5cc"   # text inks: the theme's text colour and the muted one V5 uses


def heading(title: str, subtitle: str) -> str:
    """A chart's title (the finding) and subtitle (what to do, with the colour keys in the words), as page text with
    the same look as V5's (dashboard/views/spread_graph.py), so the browser wraps them to the page."""
    return themed_text(f"<div style='font-size:1.1rem;font-weight:700;color:{INK};line-height:1.4;text-wrap:pretty'>{title}"
            f"</div><div style='font-size:0.9rem;color:{MUTED};line-height:1.5;margin-top:0.15rem;"
            f"margin-bottom:0.4rem;text-wrap:pretty'>{subtitle}</div>")


def mark(color: str, symbol: str = "●") -> str:
    """A coloured symbol to put in a sentence, as the key of the marks it names."""
    return themed_text(f"<span style='color:{color}'>{symbol}</span>")


def n_of(count: int, word: str, plural: str | None = None) -> str:
    """'1 host', '3 hosts', '1 process', '2 processes'."""
    return f"{count:,} {word if count == 1 else plural or word + 's'}"
