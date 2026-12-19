"""Page text shared by V6 and the V4 process tab: a chart's title and subtitle, and coloured keys written into
sentences."""
from __future__ import annotations

INK, MUTED = "#172033", "#475569"   # text inks: the theme's text colour and the muted one V5 uses


def heading(title: str, subtitle: str) -> str:
    """A chart's title (the finding) and subtitle (what to do, with the colour keys in the words), as page text with
    the same look as V5's (dashboard/views/spread_graph.py), so the browser wraps them to the page."""
    return (f"<div style='font-size:1.1rem;font-weight:700;color:{INK};line-height:1.4;text-wrap:pretty'>{title}"
            f"</div><div style='font-size:0.9rem;color:{MUTED};line-height:1.5;margin-top:0.15rem;"
            f"margin-bottom:0.4rem;text-wrap:pretty'>{subtitle}</div>")


def mark(color: str, symbol: str = "●") -> str:
    """A coloured symbol to put in a sentence, as the key of the marks it names."""
    return f"<span style='color:{color}'>{symbol}</span>"


def n_of(count: int, word: str, plural: str | None = None) -> str:
    """'1 host', '3 hosts', '1 process', '2 processes'."""
    return f"{count:,} {word if count == 1 else plural or word + 's'}"


# The SOC replay's cut-offs (docs/soc-loop.md), as V5 marks them: a lock before the name in text, the ink colour in
# a chart, which pops out without a new hue.
LOCK, CUT_COLOR = "🔒", INK


def held_until(words: str, held: dict, names, most: int = 3) -> str | None:
    """'isolated now 🔒 C1 until day 5 10:00, …' for the names in `held` ({name: when it is back}), at most `most`;
    None when none of them is held."""
    from dashboard.clock import moment
    names = sorted(set(names) & set(held), key=lambda x: (len(x), x))
    if not names:
        return None
    shown = ", ".join(f"{LOCK} <b>{n}</b> until {moment(held[n])}" for n in names[:most])
    return f"{words} {shown}" + (f" and {len(names) - most} more" if len(names) > most else "")


def soc_line(manual: bool, said: str, left_out: str) -> str:
    """The SOC's line over a view, in V5's words: who decides, what the SOC has cut off (said) and what the view
    leaves out because of it."""
    who = "you, on duty" if manual else "the automatic team"
    return (f"<div style='font-size:0.9rem;line-height:1.5;margin-bottom:0.5rem'><b>SOC ({who}):</b> {said}. "
            f"{left_out}</div>")
