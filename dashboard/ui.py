"""Native Streamlit components shared by the command center and workspaces."""
from html import escape
from pathlib import Path

import streamlit as st
from dashboard.appearance import themed_text

WORKSPACES = {
    "V1": ("Network rhythm", "MONITOR", "Track the pulse of the network.", "Compare hourly activity with its history and isolate periods worth reviewing.", "graphic_eq"),
    "V2": ("Activity explorer", "EXPLORE", "Find patterns in the noise.", "Compare accounts and hosts across hours, then pivot into an entity profile.", "grid_view"),
    "V3": ("Alert triage", "PRIORITIZE", "Turn signals into investigations.", "Review causal alerts, inspect the evidence, and follow an account or host.", "radar"),
    "V4": ("Entity intelligence", "INVESTIGATE", "Every entity has a story.", "Connect authentication history, first remote visits, and process activity.", "fingerprint"),
    "V5": ("Lateral movement", "TRACE", "Follow the path. Find the next host.", "Explore the spread tree and prioritize hosts on paths that continued further.", "hub"),
    "V6": ("Host communities", "SCOPE", "See the reach across communities.", "Map the investigation to machine groups and examine the accounts bridging them.", "workspaces"),
    "V7": ("Detection strategy", "CALIBRATE", "Balance coverage with analyst capacity.", "Explore alert budgets, measured recall, and detection latency in retrospective evaluation.", "tune"),
    "V8": ("Data confidence", "VALIDATE", "Know where the evidence is strong.", "Inspect collection coverage, gaps, and cleaning across the full dataset report.", "verified_user"),
    "V9": ("Compute performance", "OPTIMIZE", "Match infrastructure to the workload.", "Compare measured runtimes, concurrent demand, and capacity limits.", "memory"),
}


def inject_theme():
    st.html("<style>" + themed_text(Path(__file__).with_name("theme.css").read_text(encoding="utf-8")) + "</style>")


def navigate(target):
    st.session_state["dashboard_view"] = target


def open_view(target, label=None, key=None):
    st.button(label or f"Open {WORKSPACES[target][0]} →", key=key or f"open_{target}",
              on_click=navigate, args=(target,), width="stretch")


def view_header(code):
    name, category, title, description, _ = WORKSPACES[code]
    st.html(f'<div class="workspace-heading"><div class="eyebrow">{code} / {category} / {name}</div>'
            f'<h1>{title}</h1><p>{description}</p></div>')


def metric(label, value, detail, tone="cyan"):
    st.html(f'<div class="signal-card {escape(tone)}"><div class="signal-label">{escape(label)}</div>'
            f'<div class="signal-value">{escape(str(value))}</div><div class="signal-detail">{escape(detail)}</div></div>')


def note(label, title, detail, tone="cyan"):
    st.html(f'<div class="brief-note {escape(tone)}"><div class="eyebrow">{escape(label)}</div>'
            f'<strong>{escape(title)}</strong><p>{escape(detail)}</p></div>')
