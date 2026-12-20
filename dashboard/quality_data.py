"""Data for V8 (data quality): read the CSV files of pipeline/run_quality.py and shape them for the view.

Pure functions, no drawing. The CSV files hold counts only (reports/quality/), so V8 works without the Parquet data.
"""

import html
import json
from pathlib import Path

import pandas as pd

QUALITY_DIR = Path(__file__).resolve().parents[1] / "reports" / "quality"
CONCLUSIONS_FILE = Path(__file__).resolve().with_name("quality_conclusions.json")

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
             ".q8 th{border-top:2px solid currentColor;border-bottom:1px solid currentColor;font-weight:600}"
             ".q8 tbody tr:last-child td{border-bottom:2px solid #e6edf7}"
             ".q8 .num{text-align:right;white-space:nowrap}</style>")
    return f'{style}<table class="q8"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def spellings(auth_type_before_after: pd.DataFrame, prefix: str = "MICROSOFT_") -> tuple[int, int]:
    """How many spellings of one type there are before and after cleaning (values starting with the prefix)."""
    sub = auth_type_before_after[auth_type_before_after["auth_type"].str.startswith(prefix)]
    return int((sub["rows_raw"] > 0).sum()), int((sub["rows_clean"] > 0).sum())
