"""V5 · Spread graph: the hosts reached from an alerted host or account, as a tree that can be replayed in time."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import spread_data as sd
from dashboard.style import AMBER, BLUE, style_figure

ROOT_COLOR, GROUP_COLOR, EDGE_COLOR = "#172033", "#94a3b8", "#cbd5e1"
LABEL_COLOR, UNLABELLED_COLOR = "#b91c1c", "#94a3b8"
# Each mode: (attribute, (name, colour, symbol) when true, (name, colour, symbol) when false). Circles mark the
# category that matters, squares the other one, so shape repeats what colour says.
COLOR_BY = {
    "How the host was reached": ("is_new", ("Reached via a new edge", AMBER, "circle"),
                                 ("Reached via existing access", BLUE, "square")),
    "Red team label (evaluation)": ("labelled", ("Red team target", LABEL_COLOR, "circle"),
                                    ("Not labelled", UNLABELLED_COLOR, "square")),
}
MAX_TEXT = 60  # above this many hosts drawn one by one, names show on hover only
SIZE, DOT = 10, 6  # a host drawn on its own, a host as a dot in a block
# Replay: hosts reached in the latest step get a dark ring, not a bigger mark, because size reads as an amount.
JUST_REACHED = "#111827"


def _host_hover(r, labelled):
    lines = [f"<b>{r.host}</b>", f"hop {r.hop} · reached {sd.clock(r.t_reached)}",
             f"from {r.src_comp} as {r.src_user}",
             f"{'new edge' if r.is_new else 'existing access'} · {int(r.n_logon)} logons on this path"]
    if labelled is not None:
        lines.append("red team target" if r.host in labelled else "not labelled")
    return "<br>".join(lines)


def _height(shapes):
    return max(420, min(1800, 220 + sd.ROW_PX * (int(shapes["y"].max()) + 1)))


def _traces(shapes, members, nodes, t, t_prev, mode, labelled):
    """The five traces of the tree as of time t, always in the same order so the replay can swap them."""
    seen = sd.as_of(nodes, t).set_index("host")
    seen["labelled"] = seen.index.isin(labelled) if labelled is not None else False
    pos = shapes.set_index("id")
    dots = members[members["host"].isin(seen.index)]
    visible = pos[(pos["kind"] == "root") | ((pos["kind"] == "host") & pos.index.isin(seen.index))
                  | ((pos["kind"] == "block") & pos.index.isin(dots["block"]))]

    xs, ys = [], []
    for _, row in visible[visible["kind"] != "root"].iterrows():
        par = pos.loc[row["parent"]]
        xs += [par["hop"], row["hop"], None]
        ys += [par["y"], row["y"], None]
    traces = [go.Scatter(x=xs, y=ys, mode="lines", line={"color": EDGE_COLOR, "width": 1},
                         hoverinfo="skip", showlegend=False)]

    root = visible[visible["kind"] == "root"]
    traces.append(go.Scatter(x=root["hop"], y=root["y"], mode="markers+text", text=list(root.index),
                             textposition="middle left", marker={"symbol": "diamond", "size": 16, "color": ROOT_COLOR},
                             name="Seed", hoverinfo="text", hovertext=["start of the spread"]))

    # Hosts drawn one by one, then the dots of the blocks: same colours and symbols, dots smaller and unlabelled.
    hosts = visible[visible["kind"] == "host"]
    points = pd.concat([
        pd.DataFrame({"host": hosts.index, "x": hosts["hop"], "y": hosts["y"], "dot": False}),
        dots.assign(dot=True)[["host", "x", "y", "dot"]],
    ], ignore_index=True).join(seen, on="host")
    show_text = len(hosts) <= MAX_TEXT
    has_kids = points["host"].isin(shapes["parent"])  # labels above relays, so their edges stay clear
    attr, yes, no = COLOR_BY[mode]
    for flag, (name, color, symbol) in [(True, yes), (False, no)]:
        part = points[points[attr] == flag]
        just = part["t_reached"] > t_prev
        traces.append(go.Scatter(
            x=part["x"], y=part["y"], mode="markers+text",
            text=[h if show_text and not d else "" for h, d in zip(part["host"], part["dot"])],
            textposition=["top center" if k else "middle right" for k in has_kids[part.index]],
            textfont={"size": 12},
            marker={"size": [DOT if d else SIZE for d in part["dot"]], "color": color, "symbol": symbol,
                    "line": {"color": [JUST_REACHED if j else "white" for j in just],
                             "width": [2 if j else (0.5 if d else 1) for j, d in zip(just, part["dot"])]}},
            name=name, hoverinfo="text", hovertext=[_host_hover(r, labelled) for r in part.itertuples()]))

    blocks = visible[visible["kind"] == "block"]
    text = []
    for b, row in blocks.iterrows():
        m = seen.loc[dots.loc[dots["block"] == b, "host"]]
        label = f"{len(m)} host{'s' if len(m) != 1 else ''} that went no further"
        if labelled is not None:
            label += f"<br>{int(m['labelled'].sum())} of them labelled"
        else:
            label += f"<br>{int(m['is_new'].sum())} via a new edge"
        text.append(label)
    traces.append(go.Scatter(x=blocks["x_end"] + 0.02 if len(blocks) else [], y=blocks["top"] if len(blocks) else [],
                             mode="text", text=text, textposition="bottom right", textfont={"size": 12,
                             "color": "#475569"}, hoverinfo="skip", showlegend=False))
    return traces


def tree_title(seed_type, seed, nodes):
    by_hop = nodes.groupby("hop").size()
    who = seed if seed_type == "host" else f"Account {seed}"
    title = f"{who} reached {len(nodes)} hosts: {by_hop.get(1, 0)} directly"
    deeper = nodes[nodes["hop"] > 1]
    if len(deeper):
        relays = deeper.loc[deeper["hop"] == 2, "src_comp"].nunique()
        title += f", {len(deeper)} more through {relays} relay host{'s' if relays != 1 else ''}"
    return title


def build_figure(shapes, members, nodes, title, mode, labelled=None):
    """Tree drawn as of the last reach time, with a replay slider and a Replay button."""
    times = sd.frame_times(int(nodes["t_reached"].min()), int(nodes["t_reached"].max()))
    prevs = [times[0] - 1] + times[:-1]
    fig = go.Figure(data=_traces(shapes, members, nodes, times[-1], times[-1], mode, labelled))  # no ring at rest
    fig.frames = [go.Frame(name=str(t), data=_traces(shapes, members, nodes, t, p, mode, labelled))
                  for t, p in zip(times, prevs)]
    hops = int(shapes["hop"].max())
    rows = int(shapes["y"].max()) + 1
    per_hop = nodes.groupby("hop").size()
    for k in range(hops + 1):  # column headers written on the chart instead of axis ticks
        text = "Seed" if k == 0 else f"Hop {k} · {per_hop.get(k, 0)} hosts"
        fig.add_annotation(x=k, y=1, yref="paper", text=f"<b>{text}</b>", showarrow=False, yanchor="bottom",
                           yshift=4, font={"size": 13, "color": "#475569"})
    height = _height(shapes)
    style_figure(fig)
    fig.update_layout(  # title, legend and column headers stacked in the top margin, in pixels
        title={"text": title, "yref": "container", "y": 1 - 14 / height, "yanchor": "top"},
        height=height,
        xaxis={"range": [-0.7, hops + 0.7], "visible": False},
        yaxis={"range": [-1, rows], "visible": False},
        legend={"orientation": "h", "yref": "container", "y": 1 - 50 / height, "yanchor": "top", "x": 0,
                "itemsizing": "constant"},
        margin={"l": 20, "r": 20, "t": 110, "b": 90},
        updatemenus=[{"type": "buttons", "x": 0, "y": 0, "xanchor": "left", "yanchor": "top", "pad": {"t": 30},
                      "buttons": [{"label": "▶ Replay", "method": "animate",
                                   "args": [None, {"frame": {"duration": 500, "redraw": True},
                                                   "transition": {"duration": 0}, "fromcurrent": False}]}]}],
        sliders=[{"active": len(times) - 1, "x": 0.1, "len": 0.9, "y": 0, "yanchor": "top", "pad": {"t": 20},
                  "currentvalue": {"prefix": "Spread up to "},
                  "steps": [{"label": sd.clock(t), "method": "animate",
                             "args": [[str(t)], {"frame": {"duration": 0, "redraw": True}, "mode": "immediate",
                                                 "transition": {"duration": 0}}]} for t in times]}],
    )
    return fig


def cumulative_figure(nodes):
    """Hosts reached so far, one step line per hop, labelled at its end. Grey, because colour in the tree means
    how a host was reached, not its hop."""
    cum = sd.cumulative(nodes)
    cum["day"] = sd.to_day(cum["t"])
    times = nodes["t_reached"].sort_values()
    half, last = sd.to_day(times.iloc[(len(times) - 1) // 2]), sd.to_day(times.iloc[-1])
    fig = go.Figure()
    for hop, part in cum.groupby("hop"):
        color = ["#1e293b", "#64748b", "#94a3b8"][(hop - 1) % 3]
        fig.add_trace(go.Scatter(x=part["day"], y=part["hosts"], mode="lines", line_shape="hv",
                                 line={"color": color, "width": 2}, showlegend=False,
                                 hovertemplate=f"hop {hop}: %{{y}} hosts by day %{{x:.2f}}<extra></extra>"))
        end = part.iloc[-1]
        fig.add_annotation(x=end["day"], y=end["hosts"], text=f"Hop {hop}: {int(end['hosts'])}", showarrow=False,
                           xanchor="left", xshift=6, font={"color": color, "size": 13}, bgcolor="white")
    fig.add_vline(x=half, line_dash="dot", line_color="#94a3b8")
    fig.add_annotation(x=half, y=1, yref="paper", text="half of all hosts", showarrow=False, xanchor="left",
                       xshift=4, yanchor="top", font={"color": "#64748b", "size": 12})
    style_figure(fig)
    fig.update_layout(title=f"Half of the hosts were reached by day {half:.1f}, the last on day {last:.1f}",
                      height=340, xaxis_title="Relative day of the LANL data", yaxis_title="Hosts reached so far",
                      yaxis_rangemode="tozero", margin={"r": 110})
    return fig


@st.cache_resource
def _store(root):
    return sd.connect(root)


@st.cache_data(show_spinner="Building the spread tree…")
def _tree(root, seed_type, seed, t0, hops):
    return sd.tree(_store(root), seed_type, seed, t0, hops)


@st.cache_data
def _targets(root, seed_type, seed, t0):
    return sd.red_team_targets(_store(root), seed_type, seed, t0)


@st.cache_data(show_spinner="Drawing the tree…")
def _figure(root, seed_type, seed, t0, hops, mode):
    nodes = _tree(root, seed_type, seed, t0, hops)
    labelled = _targets(root, seed_type, seed, t0)[0] if mode != next(iter(COLOR_BY)) else None
    shapes, members = sd.layout(nodes, seed)
    return build_figure(shapes, members, nodes, tree_title(seed_type, seed, nodes), mode, labelled)


def render_spread(root, seed_type, seed, t0, key):
    c1, c2 = st.columns([1, 2])
    hops = c1.radio("Hops", [1, 2, 3], index=1, horizontal=True, key=f"{key}_hops")
    modes = list(COLOR_BY) if sd.has_labels(_store(root)) else list(COLOR_BY)[:1]
    mode = c2.radio("Color by", modes, horizontal=True, key=f"{key}_color")
    nodes = _tree(root, seed_type, seed, int(t0), hops)
    if nodes.empty:
        st.info(f"No remote logons from {seed_type} {seed} after {sd.clock(t0)}.")
        return

    labelled = seed_targets = None
    if mode != modes[0]:
        labelled, seed_targets = _targets(root, seed_type, seed, int(t0))
    cols = st.columns(3 + hops + (seed_targets is not None))
    cols[0].metric("Hosts reached", len(nodes))
    for k in range(1, hops + 1):
        cols[k].metric(f"Hop {k}", int((nodes["hop"] == k).sum()))
    cols[hops + 1].metric("Accounts used", nodes["src_user"].nunique())
    cols[hops + 2].metric("Via new edges", f"{nodes['is_new'].mean():.0%}")
    if seed_targets is not None:
        found = len(seed_targets & set(nodes["host"]))
        cols[hops + 3].metric("Labelled targets found", f"{found} / {len(seed_targets)}")

    st.plotly_chart(_figure(root, seed_type, seed, int(t0), hops, mode), width="stretch")
    st.caption("Read left to right: the seed, then the hosts it reached (hop 1), then the hosts those reached "
               "(hop 2). Within a column, hosts reached earlier are higher. Hosts that went no further are drawn as "
               "a block of small dots, one dot per host, filled in the order they were reached. Hop 1 is every "
               "remote logon from the seed after the start time; later hops follow only new edges (a user's first "
               "remote logon to that host) within 24 h of a host being reached. Drag the slider or press Replay to "
               "watch the order; hosts reached in the latest step get a dark ring. Reached means a logon arrived "
               "from the tree, not that the host is proven compromised. Times are relative days of the LANL data, "
               "not dates.")
    if labelled is not None:
        st.caption("Not labelled does not mean clean: the red team labels are incomplete (C17693 touched 534 hosts, "
                   "291 of them labelled).")
    st.plotly_chart(cumulative_figure(nodes), width="stretch")

    table = nodes.sort_values("t_reached").assign(reached=lambda d: d["t_reached"].map(sd.clock))
    table = table[["host", "hop", "reached", "src_comp", "src_user", "is_new", "n_logon"]].rename(columns={
        "host": "Host", "hop": "Hop", "reached": "Reached", "src_comp": "From host", "src_user": "Account",
        "is_new": "New edge", "n_logon": "Logons on this path"})
    if labelled is not None:
        table["Red team target"] = table["Host"].isin(labelled)
    st.dataframe(table, hide_index=True, width="stretch")


def render_from_context(ctx, key="v5_ctx"):
    """From a V3 alert: InvestigationContext(entity_type, entity_id, time_seconds)."""
    root = _root_or_stop()
    if root is not None:
        render_spread(root, ctx.entity_type, ctx.entity_id, int(ctx.time_seconds), key)


def _root_or_stop():
    root = sd.data_root()
    if root is None:
        st.error("Set LANL_OUT to the data folder (the one holding clean/ and analysis/).")
        return None
    if not sd.remote_logon_path(root).exists():
        st.error(f"{sd.remote_logon_path(root)} not found. Build it once with "
                 f"`python analysis/spread.py --out {root}` (about a minute).")
        return None
    return str(root)


def render():
    st.header("V5 · Spread graph")
    st.markdown("**User:** SOC analyst  ·  **Question:** from the alerted host or account, which hosts were reached, "
                "from where and how fast?  ·  **Decision:** which hosts to isolate and investigate first.")
    root = _root_or_stop()
    if root is None:
        return
    ctx = st.session_state.get("investigation_context")
    if ctx is not None and st.toggle("Use the alert selected in V3", value=True, key="v5_use_ctx"):
        st.caption(f"From V3: {ctx.entity_type} **{ctx.entity_id}** at {sd.clock(int(ctx.time_seconds))}")
        render_from_context(ctx)
        return
    con = _store(root)
    examples = {}
    if sd.has_labels(con):
        for s in sd.red_team_sources(con).itertuples():
            label = f"Red team source {s.seed}, first step {sd.clock(s.t0)} (evaluation)"
            examples[label] = ("host", s.seed, int(s.t0))
    choice = st.selectbox("Start from", [*examples, "Custom"], key="v5_start")
    if choice == "Custom":
        c1, c2, c3, c4, c5 = st.columns([1, 2, 1, 1, 1])
        seed_type = c1.selectbox("Seed", ["host", "user"], key="v5_type")
        seed = c2.text_input("Host or account", value="C17693", key="v5_seed").strip()
        day = c3.number_input("Relative day", 1, 58, value=2, key="v5_day")
        hour = c4.number_input("Hour", 0, 23, value=17, key="v5_hour")
        minute = c5.number_input("Minute", 0, 59, value=0, key="v5_min")
        if not seed:
            st.info("Enter a host or account.")
            return
        t0 = (int(day) - 1) * sd.DAY + int(hour) * 3600 + int(minute) * 60 + 1
    else:
        seed_type, seed, t0 = examples[choice]
    render_spread(root, seed_type, seed, t0, key="v5_manual")