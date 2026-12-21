"""Data for V8 (data quality): read the CSV files of pipeline/run_quality.py and shape them for the view.

Pure functions, no drawing. The CSV files hold counts only (reports/quality/), so V8 works without the Parquet data.
"""

from collections import deque
import html
import json
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
QUALITY_DIR = REPO_ROOT / "reports" / "quality"
CONCLUSIONS_FILE = Path(__file__).resolve().with_name("quality_conclusions.json")
LINEAGE_FILE = REPO_ROOT / "reports" / "lineage" / "lineage.json"
FAULT_MATRIX_FILE = QUALITY_DIR / "fault_matrix.csv"

SOURCES = ("auth", "flows", "dns", "proc", "redteam")
COLLECTED_SOURCES = ("auth", "flows", "dns", "proc")  # redteam is an answer key, not a collection
TABLES = ("rows_by_day", "missing_by_column", "time_vs_day", "duplicates_by_day", "auth_before_after_by_day",
          "auth_type_before_after", "ids_in_auth", "redteam_flow_match")
DAYS = range(1, 59)

# The days a source was fully collected: the typical day is the median of these. Same as pipeline/quality/01_rows_by_day.sql.
REFERENCE_DAYS = {"auth": (1, 58), "flows": (1, 15), "dns": (27, 58), "proc": (1, 58)}


class QualityDataMissing(Exception):
    """Raised when some CSV file of the quality run is not there."""


def load_quality(directory: Path = QUALITY_DIR) -> dict[str, pd.DataFrame]:
    missing = [f"{name}.csv" for name in TABLES if not (directory / f"{name}.csv").is_file()]
    if missing:
        raise QualityDataMissing("Missing in " + directory.name + "/: " + ", ".join(missing)
                                 + ". Run: python pipeline/run_quality.py --out data")
    # keep_default_na=False: "N/A" is a real auth_type value (not applicable), pandas would read it as a missing cell.
    return {name: pd.read_csv(directory / f"{name}.csv", keep_default_na=False, na_values=[""]) for name in TABLES}


def load_conclusions(path: Path = CONCLUSIONS_FILE) -> dict[str, dict[str, str]]:
    return json.loads(path.read_text(encoding="utf-8"))


def coverage_label(rows: int, typical_rows: float | None) -> str:
    """full / partial / sparse / none, the thresholds of curated/flow_coverage. No rows is always 'none'."""
    if not rows:
        return "none"
    ratio = rows / typical_rows
    if ratio >= 0.5:
        return "full"
    return "partial" if ratio >= 0.05 else "sparse"


def recompute_coverage(rows_by_day: pd.DataFrame) -> pd.DataFrame:
    """Labels derived again from the row counts alone; the test compares them with the SQL result."""
    out = []
    for source in COLLECTED_SOURCES:
        sub = rows_by_day[rows_by_day["source"] == source].sort_values("day")
        lo, hi = REFERENCE_DAYS[source]
        typical = sub[sub["day"].between(lo, hi)]["rows"].median()
        for day, rows in zip(sub["day"], sub["rows"]):
            out.append((source, day, coverage_label(rows, typical)))
    return pd.DataFrame(out, columns=["source", "day", "coverage"])


def day_ranges(days: list[int]) -> list[tuple[int, int]]:
    """Runs of consecutive days: [1, 2, 3, 5] -> [(1, 3), (5, 5)]."""
    runs: list[tuple[int, int]] = []
    for day in sorted(days):
        if runs and day == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], day)
        else:
            runs.append((day, day))
    return runs


def format_ranges(days: list[int]) -> str:
    if not days:
        return "no day"
    return ", ".join(f"{a}" if a == b else f"{a}–{b}" for a, b in day_ranges(days))


def full_days(rows_by_day: pd.DataFrame, source: str) -> list[int]:
    sub = rows_by_day[(rows_by_day["source"] == source) & (rows_by_day["coverage"] == "full")]
    return sorted(sub["day"].tolist())


def coverage_headline(rows_by_day: pd.DataFrame) -> str:
    """One sentence that states what the coverage picture says, built from the data."""
    complete = [s for s in COLLECTED_SOURCES if len(full_days(rows_by_day, s)) == len(DAYS)]
    parts = []
    if complete:
        parts.append(" and ".join(complete) + (" are" if len(complete) > 1 else " is") + " full on all 58 days")
    for source in COLLECTED_SOURCES:
        if source not in complete:
            parts.append(f"{source} is full only on days {format_ranges(full_days(rows_by_day, source))}")
    return "; ".join(parts)


def coverage_matrix(rows_by_day: pd.DataFrame, sources=COLLECTED_SOURCES) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ratio to a typical day, capped at 1 (rows = sources, columns = days), and the hover text.

    A day with no rows is NaN, never 0, so the view can paint it grey: "no data" is not "quiet".
    """
    sub = rows_by_day[rows_by_day["source"].isin(sources)]
    ratio = sub.pivot(index="source", columns="day", values="ratio_to_typical").reindex(index=list(sources), columns=list(DAYS))
    rows = sub.pivot(index="source", columns="day", values="rows").reindex(index=list(sources), columns=list(DAYS))
    label = sub.pivot(index="source", columns="day", values="coverage").reindex(index=list(sources), columns=list(DAYS))
    z = ratio.clip(upper=1.0).where(rows > 0)
    text = pd.DataFrame(
        [[("no rows" if pd.isna(rows.loc[s, d]) or rows.loc[s, d] == 0
           else f"{int(rows.loc[s, d]):,} rows · {ratio.loc[s, d]:.2f} × a typical day · {label.loc[s, d]}")
          for d in DAYS] for s in sources], index=list(sources), columns=list(DAYS))
    return z, text


def redteam_days(rows_by_day: pd.DataFrame) -> pd.DataFrame:
    sub = rows_by_day[(rows_by_day["source"] == "redteam") & (rows_by_day["rows"] > 0)]
    return sub[["day", "rows"]].rename(columns={"rows": "steps"}).reset_index(drop=True)


def derived_numbers(tables: dict[str, pd.DataFrame]) -> dict[str, str]:
    """Numbers that the hand-written conclusions quote, always taken from the CSV files."""
    ba = tables["auth_before_after_by_day"]
    match = tables["redteam_flow_match"].iloc[0]
    dups = tables["duplicates_by_day"]
    return {
        "auth_kept_pct": f"{100 * ba['rows_clean'].sum() / ba['rows_raw'].sum():.1f}",
        "redteam_flow_pct": f"{100 * match['steps_with_flow_5min'] / match['steps']:.0f}",
        "redteam_dups": str(int(dups[dups["source"] == "redteam"]["dup_rows"].sum())),
    }


SCORECARD_COLUMNS = ["Source", "Rows", "Days with data", "Full days", "Real gaps (%)", "Duplicate rows (%)",
                     "Time matches day (%)", "IDs found in auth (%)", "Use for", "Limits"]
NUMERIC_COLUMNS = {"Rows": 0, "Days with data": 0, "Full days": 0, "Real gaps (%)": 3, "Duplicate rows (%)": 3,
                   "Time matches day (%)": 3, "IDs found in auth (%)": 3}


def build_scorecard(tables: dict[str, pd.DataFrame], conclusions: dict[str, dict[str, str]]) -> pd.DataFrame:
    """One row per source. Percentages come from the CSV files; the conclusion text is written by hand."""
    rbd, miss, tvd = tables["rows_by_day"], tables["missing_by_column"], tables["time_vs_day"]
    dup, ids, ba = tables["duplicates_by_day"], tables["ids_in_auth"].set_index("source"), tables["auth_before_after_by_day"]
    numbers = derived_numbers(tables)
    rows = []
    for source in SOURCES:
        total_rows = int(rbd[rbd["source"] == source]["rows"].sum())
        days_with_data = int((rbd[rbd["source"] == source]["rows"] > 0).sum())
        if source == "auth":
            # "?" in auth_type / logon_type is "not applicable" except on LogOn rows: only those are real gaps.
            gaps = 100 * ba["logon_missing_raw"].sum() / ba["logon_raw"].sum()
        else:
            m = miss[miss["source"] == source]
            gaps = 100 * (m["n_null"] + m["n_question"] + m["n_empty"]).sum() / (m["rows"].sum())
        dup_pct = 100 * dup[dup["source"] == source]["dup_rows"].sum() / total_rows
        t = tvd[tvd["source"] == source].iloc[0]
        time_ok = 100 * (1 - t["rows_time_outside_day"] / t["rows"])
        in_auth = float("nan") if source == "auth" else 100 * ids.loc[source, "hosts_in_auth"] / ids.loc[source, "hosts"]
        c = conclusions[source]
        rows.append([source, total_rows, days_with_data, len(full_days(rbd, source)) if source != "redteam" else float("nan"),
                     gaps, dup_pct, time_ok, in_auth,
                     c["use"].format(**numbers), c["limits"].format(**numbers)])
    return pd.DataFrame(rows, columns=SCORECARD_COLUMNS)


def scorecard_html(card: pd.DataFrame) -> str:
    """Scorecard as an HTML table in the layout of the table rules of lecture 9: no vertical rules, no rules between
    rows, text left-aligned, numbers right-aligned with the same decimals in a column, header aligned with its data."""
    def cell(column: str, value) -> str:
        if column in NUMERIC_COLUMNS:
            text = "–" if pd.isna(value) else f"{value:,.{NUMERIC_COLUMNS[column]}f}"
            return f'<td class="num">{text}</td>'
        return f"<td>{html.escape(str(value))}</td>"

    head = "".join(f'<th class="{"num" if c in NUMERIC_COLUMNS else ""}">{html.escape(c)}</th>' for c in card.columns)
    body = "".join("<tr>" + "".join(cell(c, v) for c, v in zip(card.columns, row)) + "</tr>"
                   for row in card.itertuples(index=False))
    style = ("<style>.q8 {border-collapse:collapse;font-size:0.85rem;width:100%}"
             ".q8 th,.q8 td{padding:4px 10px;vertical-align:top;text-align:left;border:none}"
             ".q8 th{border-top:2px solid #172033;border-bottom:1px solid #172033;font-weight:600}"
             ".q8 tbody tr:last-child td{border-bottom:2px solid #172033}"
             ".q8 .num{text-align:right;white-space:nowrap}</style>")
    return f'{style}<table class="q8"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def spellings(auth_type_before_after: pd.DataFrame, prefix: str = "MICROSOFT_") -> tuple[int, int]:
    """How many spellings of one type there are before and after cleaning (values starting with the prefix)."""
    sub = auth_type_before_after[auth_type_before_after["auth_type"].str.startswith(prefix)]
    return int((sub["rows_raw"] > 0).sum()), int((sub["rows_clean"] > 0).sum())


# ---------------------------------------------------------------------------
# Lineage & fault-matrix helpers (pure functions, no drawing)
# ---------------------------------------------------------------------------

LINEAGE_LAYER_LABELS = {
    "raw": "Raw",
    "clean": "Clean",
    "curated": "Curated",
    "analysis": "Analysis",
    "views": "Views",
}


def load_lineage(path: Path = LINEAGE_FILE) -> dict | None:
    """Read reports/lineage/lineage.json, returning None when the file is missing."""
    p = Path(path)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def lineage_ancestors(lineage: dict, target_id: str) -> tuple[set[str], set[tuple[str, str]]]:
    """Walk backwards from target_id to raw; return (highlighted_nodes, highlighted_edges)."""
    node_ids = {n["id"] for n in lineage.get("nodes", [])}
    if target_id not in node_ids:
        return set(), set()
    incoming: dict[str, list[str]] = {}
    for edge in lineage.get("edges", []):
        incoming.setdefault(edge["dst"], []).append(edge["src"])
    nodes: set[str] = {target_id}
    edges: set[tuple[str, str]] = set()
    q: deque[str] = deque([target_id])
    while q:
        cur = q.popleft()
        for src in incoming.get(cur, []):
            edges.add((src, cur))
            if src not in nodes:
                nodes.add(src)
                q.append(src)
    return nodes, edges


def lineage_layout(lineage: dict) -> dict[str, tuple[float, float]]:
    """Fixed 5-column left-to-right coordinates (x=0..4, y spread evenly within each column)."""
    layers = lineage.get("layers") or list(LINEAGE_LAYER_LABELS)
    by_layer: dict[str, list[dict]] = {layer: [] for layer in layers}
    for node in lineage.get("nodes", []):
        by_layer.setdefault(node["layer"], []).append(node)

    pos: dict[str, tuple[float, float]] = {}
    for x, layer in enumerate(layers):
        group = by_layer.get(layer, [])
        n = len(group)
        for i, node in enumerate(group):
            y = 0.5 if n == 1 else 1.0 - i / (n - 1)
            pos[node["id"]] = (float(x), float(y))
    return pos


def lineage_unverified_summary(lineage: dict) -> str:
    """One honest sentence stating what is not verified and why."""
    nodes = lineage.get("nodes", [])
    total = len(nodes)
    counts: dict[str, int] = {}
    for n in nodes:
        counts[n["status"]] = counts.get(n["status"], 0) + 1
    non_verified = total - counts.get("VERIFIED", 0)
    if non_verified == 0:
        return f"All {total} nodes are VERIFIED with matching manifests and passing checks."
    parts = [f"{counts[s]} {s}" for s in ("STALE", "FAILED", "UNVERIFIED", "UNKNOWN") if counts.get(s)]
    why = []
    if counts.get("UNKNOWN"):
        why.append("downstream TV1/TV2/TV3-quality/TV4/TV6 outputs do not record TV3 input manifest fingerprints")
    if counts.get("STALE"):
        why.append("recorded files or upstream fingerprints changed")
    if counts.get("FAILED"):
        why.append("at least one check failed")
    if counts.get("UNVERIFIED"):
        why.append("required manifest or check files are missing")
    return (
        f"{non_verified} of {total} nodes are not verified ({', '.join(parts)}): "
        + "; ".join(why)
        + "."
    )


def load_fault_matrix(path: Path = FAULT_MATRIX_FILE) -> pd.DataFrame | None:
    """Read reports/quality/fault_matrix.csv, returning None when missing."""
    p = Path(path)
    if not p.is_file():
        return None
    return pd.read_csv(p, keep_default_na=False)


def fault_matrix_grid(
    df: pd.DataFrame,
    *,
    drop_all_skip: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[str], list[tuple[str, str]]]:
    """Shape fault_matrix.csv into (z_numeric, text_symbols, hover_text, y_labels, new_check_cells).

    Numeric codes: 0 = not caught, 1 = skip, 2 = caught, 3 = verify STALE.
    Faults that needed a new check are prefixed with '★ ' on the y-axis and their
    (y_label, new_check_id) cell is returned for highlighting.
    """
    meta_cols = {"fault_id", "fault", "layer", "needed_new_check"}
    verify_cols = [c for c in ("verify_clean", "verify_curated") if c in df.columns]
    check_cols = [c for c in df.columns if c not in meta_cols and c not in verify_cols]
    if drop_all_skip:
        check_cols = [c for c in check_cols if not (df[c] == "skip").all()]
    cols = check_cols + verify_cols

    y_labels: list[str] = []
    new_check_cells: list[tuple[str, str]] = []
    z_rows, txt_rows, hov_rows = [], [], []
    for _, row in df.iterrows():
        needed = str(row.get("needed_new_check", "")).strip()
        prefix = "★ " if needed else ""
        ylabel = f"{prefix}{row['fault_id']} · {row['fault']}"
        y_labels.append(ylabel)
        if needed and needed in cols:
            new_check_cells.append((ylabel, needed))

        zr, tr, hr = [], [], []
        for col in cols:
            val = str(row[col])
            if col in verify_cols:
                if val == "VERIFIED":
                    zr.append(0)
                    tr.append("")
                    hr.append(f"{row['fault_id']} · {col}: VERIFIED (not flagged)")
                else:
                    zr.append(3)
                    tr.append("S" if val == "STALE" else "!")
                    hr.append(f"{row['fault_id']} · {col}: {val} (flagged)")
            else:
                if val == "caught":
                    zr.append(2)
                    tr.append("✓")
                    tag = " [NEW CHECK]" if needed == col else ""
                    hr.append(f"{row['fault_id']} · {col}: caught{tag}")
                elif val == "skip":
                    zr.append(1)
                    tr.append("–")
                    hr.append(f"{row['fault_id']} · {col}: skipped on day-2 sample")
                else:
                    zr.append(0)
                    tr.append("")
                    hr.append(f"{row['fault_id']} · {col}: not caught")
        z_rows.append(zr)
        txt_rows.append(tr)
        hov_rows.append(hr)

    z = pd.DataFrame(z_rows, index=y_labels, columns=cols)
    txt = pd.DataFrame(txt_rows, index=y_labels, columns=cols)
    hov = pd.DataFrame(hov_rows, index=y_labels, columns=cols)
    return z, txt, hov, y_labels, new_check_cells


def fault_headline(df: pd.DataFrame) -> str:
    """Build a finding-based title from fault_matrix.csv."""
    meta_cols = {"fault_id", "fault", "layer", "needed_new_check", "verify_clean", "verify_curated"}
    check_cols = [c for c in df.columns if c not in meta_cols]
    n = len(df)
    by_check = int(df[check_cols].eq("caught").any(axis=1).sum()) if check_cols else 0
    verify_cols = [c for c in ("verify_clean", "verify_curated") if c in df.columns]
    by_verify = int(df[verify_cols].ne("VERIFIED").any(axis=1).sum()) if verify_cols else 0
    any_caught = int((df[check_cols].eq("caught").any(axis=1) | df[verify_cols].ne("VERIFIED").any(axis=1)).sum())
    new_checks = sorted({str(x).strip() for x in df.get("needed_new_check", []) if str(x).strip()})
    if any_caught == n:
        suffix = f"; {', '.join(new_checks)} added after first miss" if new_checks else ""
        return f"All {n} injected faults are caught ({by_check} by checks, {by_verify} by verify_layer{suffix})"
    return f"{any_caught} of {n} injected faults are caught ({by_check} by checks, {by_verify} by verify_layer)"
