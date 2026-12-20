"""Per-browser appearance, following Streamlit's persistent theme preference."""
import re

import plotly.graph_objects as go
import streamlit as st
from streamlit.components.v2 import component

PALETTES = {
    "dark": {
        "background": "#080f1c", "panel": "#101b2d", "text": "#e6edf7",
        "muted": "#a5b5ca", "border": "#23334b", "grid": "#223148",
        "blue": "#59adff", "teal": "#2dd4bf", "amber": "#fbbf60", "purple": "#b79aff",
        "hover": "#1a2b43", "glow": "#132c3c", "raised": "#142237", "inset": "#0d1727",
        "selected": "#17383e", "accent": "#5eead4", "highlight": "#26394f",
    },
    "light": {
        "background": "#f4f7fb", "panel": "#ffffff", "text": "#17263d",
        "muted": "#50627a", "border": "#cbd5e1", "grid": "#dbe3ed",
        "blue": "#1769b3", "teal": "#087f72", "amber": "#986000", "purple": "#7551b8",
        "hover": "#ffffff", "glow": "#dceef0", "raised": "#edf3fa", "inset": "#f1f5fa",
        "selected": "#d8f0eb", "accent": "#087f72", "highlight": "#dceaf7",
    },
}

PRESENTATION_KEY = "dashboard_presentation"
CURRENT = "Current"
RESTORED = "Previous GUI"


def presentation():
    """Presentation preset for this browser session."""
    return st.session_state.get(PRESENTATION_KEY, CURRENT)


def mode():
    """Component feedback closes the native context's first-rerun theme lag."""
    observed = st.session_state.get("appearance_sync", {}).get("mode")
    return observed if observed in PALETTES else (st.context.theme.type or "dark")


def palette():
    return PALETTES[mode()]


# A CCv2 renderer is called when the native theme changes. Only a changed mode
# is sent back: no timers, preference overrides, global config or rerun loops.
_SYNC = component("appearance_sync", js=r"""
export default function ({parentElement, data, setStateValue}) {
  // Theme variables are committed after the renderer runs. Read them in the
  // next frame so a native appearance change cannot report the previous mode.
  const frame = requestAnimationFrame(() => {
    const host = parentElement.host ?? parentElement;
    const background = getComputedStyle(host).getPropertyValue('--st-background-color').trim();
    if (!background || background === 'unset') return;
    // A light-DOM probe inside a shadow host has no computed color. Canvas
    // resolves CSS colors without needing a visible element or an extra slot.
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const context = canvas.getContext('2d');
    if (!context) return;
    context.fillStyle = background;
    context.fillRect(0, 0, 1, 1);
    const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
    const mode = red * .2126 + green * .7152 + blue * .0722 > 128 ? 'light' : 'dark';
    if (mode !== data.mode) setStateValue('mode', mode);
  });
  return () => cancelAnimationFrame(frame);
}
""")


def sync_appearance():
    """Refresh Python-rendered figures on a native appearance change."""
    st.html("<style>.st-key-appearance_sync { display: none; }</style>")
    _SYNC(key="appearance_sync", data={"mode": mode()}, height=0, on_mode_change=lambda: None)


# Legacy chart colors retain their meaning; only dark surfaces and pale inks
# need their light-mode equivalents. Cell-specific white/dark contrast remains.
LIGHT_COLORS = {
    "#080f1c": "#f4f7fb", "#101b2d": "#ffffff", "#101c2e": "#ffffff",
    "#0d1727": "#f1f5fa", "#0d1829": "#f1f5fa", "#142237": "#edf3fa",
    "#0e1829": "#ffffff", "#112334": "#edf3fa", "#132237": "#edf3fa",
    "#0e192a": "#ffffff", "#132c3c": "#dceef0", "#1a2b43": "#ffffff",
    "#e6edf7": "#17263d", "#93a4bc": "#50627a", "#a4b5cc": "#50627a",
    "#a5b5ca": "#50627a", "#8094ae": "#50627a", "#8b9eb7": "#50627a",
    "#6f849f": "#50627a", "#a6b7cd": "#50627a", "#c5d5e9": "#17263d",
    "#b6cddd": "#24445c", "#223148": "#dbe3ed", "#23334b": "#cbd5e1",
    "#26364a": "#e2e8f0", "#26394f": "#dceaf7", "#17253a": "#e2e8f0",
    "#18283e": "#e4eef8", "#30435b": "#94a3b8", "#344a64": "#8293a8",
    "#3c5876": "#94a3b8", "#59adff": "#1769b3", "#2dd4bf": "#087f72",
    "#5eead4": "#087f72", "#52d9cf": "#087f72", "#fbbf60": "#986000",
    "#ffd18a": "#986000", "#b79aff": "#7551b8", "#fb7185": "#bd3352",
    "#17383e": "#d8f0eb", "#78f1dc": "#086d62", "#2e7b79": "#62aaa1",
    "#15343b": "#d8f0eb", "#287277": "#62aaa1", "#162b39": "#e3edf7",
    "#2a5260": "#b8cddd", "#294353": "#b8cddd", "#315652": "#a0cfc6",
    "#14332f": "#d8f0eb", "#7ee7ce": "#086d62", "#1b4149": "#c5e5e0",
}
_HEX = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")


def themed_text(value):
    """Adapt legacy HTML/CSS inks without changing data or geometry."""
    if mode() == "dark":
        return value
    return _HEX.sub(lambda match: LIGHT_COLORS.get(match[0].lower(), match[0]), value)


def themed_figure(figure):
    """Copy and adapt visual attributes; never change plotted data or cached figures."""
    if mode() == "dark":
        return go.Figure(figure)

    def adapt(value, field=""):
        if field in {"x", "y", "z", "customdata", "ids", "values", "labels"}:
            return value
        if isinstance(value, dict):
            return {key: adapt(item, key) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [adapt(item, field) for item in value]
        if isinstance(value, str):
            return themed_text(value)
        return value

    return go.Figure(adapt(figure.to_plotly_json()))
