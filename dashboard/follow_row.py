"""Keeps a marked row of an st.dataframe in view as the list sorts again.

A row marked by name keeps its mark as the list sorts again, but can end up out of sight; and Streamlit draws a list
anew, back at its top, when its tab opens again and (1.53) whenever one of its cells changes. follow_row scrolls the
list to the marked row when the list is drawn anew or the row moves out of sight, and otherwise leaves the list where
the user put it. A row just let go (traced) is scrolled to once and lit up, so its place is not lost as the list widens.
"""
from streamlit.components.v2 import component

_JS = """
export default function ({ data, parentElement }) {
  const ROW = 35;  // the height of a list's header and of each row, in px
  // The container that holds the list and this script: it stays when Streamlit draws the list anew.
  const block = parentElement.closest("[data-testid=stVerticalBlock]");
  const last = block.followMark;
  block.followMark = { selector: data.selector, row: data.row };
  block.followTrace = data.trace;
  if (last && last.row !== data.row) block.followMoved = true;
  const scrollerOf = () => {
    const box = document.querySelector(block.followMark.selector);
    return box && box.querySelector(".dvn-scroller");
  };
  // Scrolls a row to the middle of the list when it is out of sight: smoothly when the marked row moved in a list
  // still on screen, so the eye can follow it there; at once otherwise. False while the list is not drawn that far.
  const show = (scroller, row, smooth = false) => {
    const top = ROW + row * ROW, view = scroller.scrollTop, room = scroller.clientHeight;
    if (top >= scroller.scrollHeight) return false;
    if (top < view + ROW || top + ROW > view + room)
      scroller.scrollTo({ top: top - room / 2, behavior: smooth ? "smooth" : "auto" });
    return true;
  };
  // Lights a row up twice, as the tree's ring goes out twice: the marked rows' grey, multiplied so the text stays dark,
  // with the tree's dark outline. Laid over the list, which draws its rows on a canvas, and kept on the row each frame,
  // as the list scrolls or still grows.
  const light = (scroller, row) => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const frame = scroller.closest("[data-testid=stDataFrame]"), glow = document.createElement("div");
    const left = scroller.getBoundingClientRect().left - frame.getBoundingClientRect().left;
    glow.style.cssText = `position:absolute;z-index:1;pointer-events:none;left:${left}px;height:${ROW}px;
      width:${scroller.clientWidth}px;background:#e2e8f0;mix-blend-mode:multiply;box-shadow:inset 0 0 0 2px #172033`;
    const keep = () => {
      const y = ROW + row * ROW - scroller.scrollTop;
      glow.style.top = scroller.getBoundingClientRect().top - frame.getBoundingClientRect().top + y + "px";
      glow.style.visibility = y >= ROW && y + ROW <= scroller.clientHeight ? "visible" : "hidden";
      if (glow.isConnected) requestAnimationFrame(keep);
    };
    frame.appendChild(glow);
    keep();
    glow.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 600, iterations: 2, easing: "ease-in", fill: "both" })
      .onfinish = () => glow.remove();
  };
  // Shows the row just let go once, then the marked row: when the list is drawn, or the row moved. Each waits, as the
  // list keeps changing while it is drawn, until the list has a size and holds the row.
  const update = () => {
    const scroller = scrollerOf();
    if (!scroller || !scroller.clientHeight) return;
    const mark = block.followMark, trace = block.followTrace;
    if (trace && trace.token !== block.followTraced && show(scroller, trace.row)) {
      block.followTraced = trace.token;
      light(scroller, trace.row);
    }
    if (mark.row < 0) return;
    const fresh = !scroller.followed;
    if ((fresh || block.followMoved) && show(scroller, mark.row, !fresh)) {
      scroller.followed = true;
      block.followMoved = false;
    }
  };
  if (!block.followWatched) {
    block.followWatched = true;
    new MutationObserver(update).observe(block, { childList: true, subtree: true });
  }
  update();
}
"""

_FOLLOW = component("follow_row", js=_JS, isolate_styles=False)


def follow_row(selector, row, key, trace=None):
    """Keep row `row` (counted from 0, -1 for none) of the list in the element the CSS selector names in view, as the
    module says. trace: {"row", "token"}, a row just let go: a token not seen before scrolls the list to that row once
    and lights it up. Called in the container that holds the list, which it watches for the list being drawn anew."""
    _FOLLOW(key=key, data={"selector": selector, "row": int(row), "trace": trace})
