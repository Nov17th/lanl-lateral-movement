#!/usr/bin/env python3
"""TV4 b5: answer checklist Q1-Q8 (docs/review_checklist.md) from the data for manual_review_top50.csv.

Each answer is Yes / No / No data, with the numbers behind it in e_* columns, so a second reviewer (TV3) can
check every answer. The label follows the checklist: (b) if Q1, (c) if >= 2 Yes in Q5-Q8, else (a).

Thresholds (the checklist gives none; change them here and rerun):
  Q2 Service/Batch share of peak-hour logons >= 0.5
  Q3 active on >= 20 of the 28 quiet days (31-58) and median >= 5 destinations per active day
  Q4 top destination: median distinct users per day (days 1-58, 0 when idle) >= 10
  Q5 >= 3 new edges (user-host pair, first logon ever) from the source host in the peak hour, counting only
     users seen before day d (per-account burn-in: every edge of a brand-new account is new)
  Q6 peak-hour NTLM share >= 0.2 while the account's NTLM share on days 1..d-1 < 0.05 (No data: no history)
  Q7 source host made remote logons on <= 1 of days d-7..d-1 (No data: host first seen on day d)
  Q8 a process first seen on top_dst_comp starts 0-600 s after a peak-hour logon to it
     (No data: no proc rows on that host before day d - per-host burn-in, every process is new)

Usage:
    python analysis/review_evidence.py --out "$LANL_OUT" [--reviewer TV4]
Writes tv4/manual_review_top50_tv4.csv. Then:
    python analysis/apply_exclusions.py --out "$LANL_OUT" --apply-rules --tv4-csv <that csv>
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import duckdb
import pandas as pd

YES, NO, ND = "Yes", "No", "No data"


def yn(cond: bool | None) -> str:
    return ND if cond is None else (YES if cond else NO)


def main() -> None:
    ap = argparse.ArgumentParser(description="Answer review checklist Q1-Q8 from data (TV4 b5).")
    ap.add_argument("--out", default=os.environ.get("LANL_OUT"), required=os.environ.get("LANL_OUT") is None)
    ap.add_argument("--csv", default="tv4/manual_review_top50.csv", help="relative to --out")
    ap.add_argument("--reviewer", default="TV4")
    args = ap.parse_args()

    out = Path(args.out)
    data = out.parent
    r = pd.read_csv(out / args.csv)
    days = sorted(r["day"].unique())
    p = lambda x: str(x).replace("\\", "/")  # noqa: E731

    con = duckdb.connect()
    con.register("k", r[["alert_id", "user_id", "day", "peak_hour", "primary_src_comp", "top_dst_comp"]])
    con.execute(f"CREATE VIEW h AS SELECT * FROM read_parquet('{p(out / 'tv4' / '_hourly_edges' / '*.parquet')}')")
    con.execute(f"CREATE VIEW dh AS SELECT * FROM read_parquet('{p(data / 'curated' / 'dim_host.parquet')}')")
    auth_files = [p(data / "clean" / "auth" / f"day={d}" / "*.parquet") for d in days]
    # Peak-hour logons of each alert, all rows (no hygiene filter) so Q1 can see what should have been dropped.
    con.execute(
        f"""
        CREATE TEMP TABLE lg AS
        SELECT k.alert_id, a.time, a.src_user, a.src_comp, a.dst_comp, a.auth_type, a.logon_type
        FROM read_parquet({auth_files}) a
        JOIN k ON a.src_user = k.user_id AND a.day = k.day
              AND CAST(FLOOR(((a.time - 1) % 86400) / 3600) AS INTEGER) = k.peak_hour
        WHERE a.auth_orient = 'LogOn'
        """
    )

    ev = con.execute(
        """
        WITH
        q1 AS (SELECT alert_id,  -- remote rows only: those are what the alert is built on
                      SUM(CASE WHEN src_user LIKE '%$@%' OR src_user LIKE 'SYSTEM@%' OR src_user LIKE 'ANONYMOUS LOGON@%'
                                 OR src_comp = '?' OR dst_comp = '?' THEN 1 ELSE 0 END) AS e1_bad_rows,
                      COUNT(*) AS e_remote_logons,
                      AVG(CASE WHEN logon_type IN ('Service', 'Batch') THEN 1.0 ELSE 0.0 END) AS e2_service_batch_share
               FROM lg WHERE src_comp <> dst_comp GROUP BY 1),
        q3 AS (SELECT user_id, COUNT(*) AS e3_quiet_days, MEDIAN(n_dst) AS e3_median_dst
               FROM (SELECT user_id, day, COUNT(DISTINCT dst_comp) AS n_dst FROM h
                     WHERE day BETWEEN 31 AND 58 AND user_id IN (SELECT user_id FROM k) GROUP BY 1, 2) GROUP BY 1),
        q4d AS (SELECT dst_comp, day, COUNT(DISTINCT user_id) AS n_users FROM h
                WHERE dst_comp IN (SELECT top_dst_comp FROM k) GROUP BY 1, 2),
        q4 AS (SELECT t.top_dst_comp, MEDIAN(COALESCE(q4d.n_users, 0)) AS e4_median_users_day
               FROM (SELECT DISTINCT top_dst_comp FROM k) t
               CROSS JOIN range(1, 59) AS d(day)
               LEFT JOIN q4d ON q4d.dst_comp = t.top_dst_comp AND q4d.day = d.day
               GROUP BY 1),
        pairs AS (SELECT DISTINCT k.alert_id, h.user_id, h.dst_comp, (k.day - 1) * 24 + k.peak_hour AS hb
                  FROM h JOIN k ON h.src_comp = k.primary_src_comp AND h.day = k.day AND h.hour_of_day = k.peak_hour),
        first_bin AS (SELECT user_id, dst_comp, MIN(hour_bin) AS fb FROM h
                      WHERE (user_id, dst_comp) IN (SELECT user_id, dst_comp FROM pairs) GROUP BY 1, 2),
        user_first AS (SELECT user_id, MIN(day) AS ufd FROM h WHERE user_id IN (SELECT user_id FROM pairs) GROUP BY 1),
        q5 AS (SELECT p.alert_id, SUM(CASE WHEN f.fb = p.hb THEN 1 ELSE 0 END) AS e5_new_edges_from_src,
                      SUM(CASE WHEN f.fb = p.hb AND u.ufd * 24 - 24 < p.hb - p.hb % 24 THEN 1 ELSE 0 END)
                        AS e5_new_edges_known_users
               FROM pairs p JOIN first_bin f USING (user_id, dst_comp) JOIN user_first u USING (user_id) GROUP BY 1),
        q6 AS (SELECT k.alert_id,
                      SUM(CASE WHEN h.day = k.day AND h.hour_of_day = k.peak_hour THEN h.n_ntlm END) * 1.0
                        / SUM(CASE WHEN h.day = k.day AND h.hour_of_day = k.peak_hour THEN h.n_events END) AS e6_ntlm_peak,
                      SUM(CASE WHEN h.day < k.day THEN h.n_ntlm END) * 1.0
                        / SUM(CASE WHEN h.day < k.day THEN h.n_events END) AS e6_ntlm_hist,
                      COUNT(DISTINCT CASE WHEN h.day BETWEEN k.day - 7 AND k.day - 1 THEN h.day END) AS e_user_days_prev7
               FROM k JOIN h ON h.user_id = k.user_id AND h.day <= k.day GROUP BY 1),
        q7 AS (SELECT k.alert_id, ANY_VALUE(dh.first_day) AS e7_src_first_day,
                      COUNT(DISTINCT h.day) AS e7_src_out_days_prev7
               FROM k LEFT JOIN dh ON dh.host = k.primary_src_comp
               LEFT JOIN h ON h.src_comp = k.primary_src_comp AND h.day BETWEEN k.day - 7 AND k.day - 1
               GROUP BY 1)
        SELECT k.alert_id, q1.*, q3.e3_quiet_days, q3.e3_median_dst, q4.e4_median_users_day, q5.e5_new_edges_from_src, q5.e5_new_edges_known_users,
               q6.e6_ntlm_peak, q6.e6_ntlm_hist, q6.e_user_days_prev7, q7.e7_src_first_day, q7.e7_src_out_days_prev7
        FROM k
        LEFT JOIN q1 USING (alert_id) LEFT JOIN q3 USING (user_id) LEFT JOIN q4 USING (top_dst_comp)
        LEFT JOIN q5 USING (alert_id) LEFT JOIN q6 USING (alert_id) LEFT JOIN q7 USING (alert_id)
        """
    ).df().drop(columns=["alert_id_1"], errors="ignore")

    # Q8: first time each (destination, process) is seen in proc, up to the last alert day.
    proc_files = [p(f) for d in range(1, max(days) + 1) if (f := data / "out" / "proc" / f"day={d}").is_dir()]
    proc_files = [f + "/*.parquet" for f in proc_files]
    q8 = con.execute(
        f"""
        WITH lt AS (SELECT lg.*, k.day FROM lg JOIN k USING (alert_id) WHERE lg.dst_comp = k.top_dst_comp
                    AND lg.src_comp <> lg.dst_comp),  -- checklist: the logon that adds most to the score
        dst AS (SELECT DISTINCT dst_comp FROM lt),
        pr AS (SELECT comp, proc, time, day FROM read_parquet({proc_files}, hive_partitioning = true)
               WHERE comp IN (SELECT dst_comp FROM dst)),
        firsts AS (SELECT comp, proc, MIN(time) AS t0 FROM pr GROUP BY 1, 2),
        seen AS (SELECT comp, MIN(day) AS pfd FROM pr GROUP BY 1)
        SELECT lt.alert_id,
               COUNT(DISTINCT CASE WHEN seen.pfd < lt.day THEN lt.dst_comp END) AS e8_dst_with_proc_before,
               COUNT(DISTINCT f.proc) AS e8_new_procs_10min
        FROM lt
        LEFT JOIN seen ON seen.comp = lt.dst_comp
        LEFT JOIN firsts f ON f.comp = lt.dst_comp AND f.t0 BETWEEN lt.time AND lt.time + 600
        GROUP BY 1
        """
    ).df()
    con.close()

    ev = r.drop(columns=[c for c in r.columns if c in ("reviewer", "label", "note") or c[:1] == "q"]).merge(
        ev, on="alert_id", how="left").merge(q8, on="alert_id", how="left")

    ev["reviewer"] = args.reviewer
    ev["q1"] = [yn(x > 0) for x in ev["e1_bad_rows"].fillna(0)]
    ev["q2"] = [yn(x >= 0.5) for x in ev["e2_service_batch_share"].fillna(0)]
    ev["q3"] = [yn(d >= 20 and m >= 5) for d, m in zip(ev["e3_quiet_days"].fillna(0), ev["e3_median_dst"].fillna(0))]
    ev["q4"] = [yn(x >= 10) for x in ev["e4_median_users_day"].fillna(0)]
    ev["q5"] = [yn(x >= 3) for x in ev["e5_new_edges_known_users"].fillna(0)]
    ev["q6"] = [ND if pd.isna(hi) else yn(pk >= 0.2 and hi < 0.05) for pk, hi in zip(ev["e6_ntlm_peak"].fillna(0), ev["e6_ntlm_hist"])]
    ev["q7"] = [ND if pd.isna(fd) or fd >= d else yn(n <= 1)
                for fd, d, n in zip(ev["e7_src_first_day"], ev["day"], ev["e7_src_out_days_prev7"])]
    ev["q8"] = [ND if not w else yn(n > 0) for w, n in zip(ev["e8_dst_with_proc_before"].fillna(0), ev["e8_new_procs_10min"].fillna(0))]

    def label(row: pd.Series) -> tuple[str, str]:
        if row["q1"] == YES:
            return "b", f"{int(row['e1_bad_rows'])} peak-hour remote rows are $/system/? (should be filtered)"
        n_attack = sum(row[f"q{i}"] == YES for i in range(5, 9))
        if n_attack >= 2:
            return "c", f"{n_attack} Yes in Q5-Q8; src {row['primary_src_comp']} -> dst {row['top_dst_comp']}"
        rules = []
        if row["e_user_days_prev7"] == 0:
            rules.append("h_active_days_7 = 0 (cold_start_account)")
        if row["q2"] == YES:
            rules.append("logon_type IN ('Service','Batch')")
        if row["q3"] == YES:
            rules.append("regular multi-host account on days 31-58")
        if row["q4"] == YES:
            rules.append(f"dst {row['top_dst_comp']} is a shared server")
        return "a", "; ".join(rules) or "no reason found"

    ev[["label", "note"]] = ev.apply(lambda x: pd.Series(label(x)), axis=1)
    dst = out / "tv4" / "manual_review_top50_tv4.csv"
    ev.to_csv(dst, index=False, encoding="utf-8-sig")
    print(f"[b5] Wrote {dst}")
    print(ev[["alert_id"] + [f"q{i}" for i in range(1, 9)] + ["label", "note"]].to_string(index=False))

    # Checklist rule: No data counts as No. Cold-start accounts lack history, so Q6/Q7 are often No data:
    # report how many (a) labels would turn (c) if No data counted as Yes instead.
    q = ev[[f"q{i}" for i in range(5, 9)]]
    flip = (ev["label"] == "a") & ((q == YES) | (q == ND)).sum(axis=1).ge(2)
    print(f"[b5] Sensitivity: {int(flip.sum())} of {int((ev['label'] == 'a').sum())} (a) labels become (c) "
          f"if No data counted as Yes: {', '.join(ev.loc[flip, 'alert_id'].astype(str)) or '-'}")
    print("\nLabels:", ev["label"].value_counts().to_dict())


if __name__ == "__main__":
    main()
