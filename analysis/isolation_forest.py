#!/usr/bin/env python3
"""Isolation Forest scores per user-hour, with and without the new-process features: a second opinion next to
the z-score (analysis/score_anomalies.py).

Unsupervised, because a real network has no labels. Training is causal: day d is scored by a forest fitted on
days d-7..d-1 only. Feature sets come from analysis/feature_spec.py (no_ntlm, full, no_ntlm without the
source-host group), each with and without the proc features of analysis/sql/if_01_user_hour_proc_features.sql.
No labels are read here; analysis/evaluate_ml.py evaluates the scores.

    python -I analysis/isolation_forest.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite

Reads   <LANL_OUT>/tv4/features_user_hour.parquet, <data>/curated/tv6/logon_proc/
Writes  <data>/curated/tv6/b3/if_user_hour.parquet       one row per user-hour on days 4-58, one score per model
        <data>/curated/tv6/b3/if_user_day.parquet        max score per user-day, peak hour of the main model
        <data>/curated/tv6/b3/if_user_hour_seeds.parquet one row per user-hour, one score per model and seed (seed check)
        reports/tv6/isolation_forest/: report.md, checks.json, fits.csv, manifest.json
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SQL_DIR = HERE / "sql"

DAY_S, HOUR_S = 86_400, 3_600
KEYS = ["user_id", "day", "hour_of_day", "hour_bin"]
CONTEXT = ["primary_src_comp", "top_dst_comp"]
# proc feature -> transform; the features are defined in analysis/sql/if_01_user_hour_proc_features.sql
PROC_FEATURES = {"proc_n_dst_new": "log1p", "proc_share_new": "none", "proc_max_rarity": "none"}
MAIN_MODEL = "if_no_ntlm_proc"
LABEL_WORDS = ("redteam", "red_team", "is_rt", "rt_event", "label")
CHECK_COLUMNS = {"id": "ID", "check": "Check", "status": "Status", "value": "Value", "expect": "Expected"}
SCORE_COLUMNS = {"model": "Model", "mean": "Mean", "50%": "Median", "99%": "p99", "99.9%": "p99.9", "max": "Max",
                 "fit_s": "Fit time, all days and seeds (s)"}


def q(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def code_commit(src: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def model_specs(fs) -> dict:
    """model name -> input columns (registry order, then proc features). The no_srchost pair also drops the
    source-host group, which can single out the attacker's one source host C17693."""
    no_ntlm, full = fs.get_feature_names("user_hour", "no_ntlm"), fs.get_feature_names("user_hour", "full")
    tags = fs.ABLATION_SETS["no_ntlm"] & fs.ABLATION_SETS["no_srchost"]
    no_src = [f.name for f in fs.get_feature_defs("user_hour", "full") if f.ablation_tag in tags]
    proc = list(PROC_FEATURES)
    return {"if_no_ntlm": no_ntlm, "if_no_ntlm_proc": no_ntlm + proc, "if_full": full, "if_full_proc": full + proc,
            "if_no_ntlm_no_srchost": no_src, "if_no_ntlm_no_srchost_proc": no_src + proc}


def transforms(fs) -> dict:
    """column -> transform: INTEGER counts get log1p; ratios and the 0/1 off-hours flag stay as they are."""
    out = {f.name: ("log1p" if f.dtype == "INTEGER" else "none") for f in fs.get_feature_defs("user_hour", "full")}
    out.update(PROC_FEATURES)
    return out


def create_proc_table(con) -> None:
    """proc_uh: the proc features per (src_user, hour), from the logon_proc view."""
    con.execute("CREATE TEMP TABLE proc_uh AS " + (SQL_DIR / "if_01_user_hour_proc_features.sql").read_text())


def joined_frame(con, feat_names: list[str]) -> pd.DataFrame:
    """features_user_hour (view feat) joined 1:1 with proc_uh, one row per user-hour, ordered by day, hour, account:
    the rows every fit and score reads."""
    return con.execute(f"""
        SELECT {', '.join('t.' + c for c in KEYS + CONTEXT + feat_names)},
               p.n_logons_remote, p.n_logons_covered,
               p.proc_n_dst_new, p.proc_share_new, p.proc_max_rarity
        FROM feat t JOIN proc_uh p ON t.user_id = p.src_user AND t.hour_bin = p.hour
        ORDER BY t.day, t.hour_bin, t.user_id
    """).df()


def model_matrices(df: pd.DataFrame, specs: dict, tf: dict) -> dict:
    """model -> float32 input matrix, rows as df: INTEGER counts log1p, the rest as they are; a NULL proc feature
    (no covered logon in the hour) is 0, so missing proc data can never raise a score."""
    inputs = {}
    for c in sorted({c for cols_ in specs.values() for c in cols_}):
        v = df[c].astype("float64").fillna(0.0).to_numpy()  # only proc columns can be NULL (K4)
        inputs[c] = (np.log1p(np.clip(v, 0, None)) if tf[c] == "log1p" else v).astype(np.float32)
    return {m: np.column_stack([inputs[c] for c in cols_]) for m, cols_ in specs.items()}


def forest(seed: int, n_estimators: int, max_samples: int, threads: int) -> IsolationForest:
    """The forest every fit uses."""
    return IsolationForest(n_estimators=n_estimators, max_samples=max_samples, contamination="auto", max_features=1.0,
                           bootstrap=False, n_jobs=threads, random_state=seed)


def md_table(df: pd.DataFrame, columns: dict[str, str], formats: dict[str, str] | None = None) -> str:
    """Markdown table of `columns` ({name: header}); `formats` = {name: format spec}, NaN shown as n/a."""
    cells = df[list(columns)].copy()
    for c, spec in (formats or {}).items():
        cells[c] = ["n/a" if pd.isna(v) else format(v, spec) for v in cells[c]]
    rows = ["| " + " | ".join(map(str, r)) + " |" for r in cells.itertuples(index=False)]
    return "\n".join(["| " + " | ".join(columns.values()) + " |", "|" + "---|" * len(columns), *rows])


def write_report(path: Path, manifest: dict, checks: list, run: dict, scores: pd.DataFrame, fits: list) -> None:
    v = manifest["versions"]
    dist = scores.describe(percentiles=[0.5, 0.99, 0.999]).T.rename(index=lambda c: c.removeprefix("score_"))
    dist["fit_s"] = pd.DataFrame(fits).groupby("model")["seconds"].sum()
    models = pd.DataFrame({"model": list(manifest["models"]),
                           "inputs": [f"{len(c)}: {', '.join(c)}" for c in manifest["models"].values()]})
    run_rows = pd.DataFrame(list(run.items()) + list(manifest["params"].items()), columns=["item", "value"])
    outputs = pd.DataFrame([{"file": k, **o} for k, o in manifest["outputs"].items()])
    lines = [
        "# Isolation Forest scores", "",
        f"Generated by `{manifest['script']}` on {manifest['finished_utc']} ({manifest['runtime_s']} s; scikit-learn "
        f"{v['scikit-learn']}, DuckDB {v['duckdb']}). Do not edit by hand; rerun the script. No labels are read here "
        "(evaluation: `analysis/evaluate_ml.py`). Method: `docs/tv6-iteration-log.md`.", "",
        "## Run", "", md_table(run_rows, {"item": "Item", "value": "Value"}), "",
        f"## Models (main: `{manifest['params']['main_model']}`)", "", md_table(models, {"model": "Model", "inputs": "Inputs"}), "",
        "## Checks", "", md_table(pd.DataFrame(checks), CHECK_COLUMNS), "",
        "## Score per user-hour (main seed)", "",
        md_table(dist.reset_index(names="model"), SCORE_COLUMNS, {c: ".3f" for c in ("mean", "50%", "99%", "99.9%", "max")}
                 | {"fit_s": ".0f"}), "",
        "## Outputs (`<data>/curated/tv6/b3/`)", "",
        md_table(outputs, {"file": "File", "rows": "Rows", "bytes": "Bytes"}, {"rows": ",", "bytes": ","}), "",
        "Column meanings: `docs/tv6-data-dictionary.md`.",
    ]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lanl-out", default=os.environ.get("LANL_OUT"),
                    help="folder holding tv4/features_user_hour.parquet (default: $LANL_OUT)")
    ap.add_argument("--data", required=True, help="data root holding curated/tv6/logon_proc")
    ap.add_argument("--reports", default=str(REPO / "reports" / "tv6" / "isolation_forest"))
    ap.add_argument("--seeds", default="0,1,2", help="random seeds; the first one is the main run")
    ap.add_argument("--n-estimators", type=int, default=100, help="trees per forest (sklearn default)")
    ap.add_argument("--max-samples", type=int, default=256, help="rows per tree (sklearn 'auto' = 256)")
    ap.add_argument("--train-days", type=int, default=7, help="training window: days d-N..d-1")
    ap.add_argument("--first-day", type=int, default=4, help="first scored day (days 1-3 are warm-up)")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--no-hash", action="store_true")
    args = ap.parse_args()
    if not args.lanl_out:
        sys.exit("--lanl-out or LANL_OUT is required")

    t_start = time.time()
    lanl, data = Path(args.lanl_out), Path(args.data)
    sys.path.insert(0, str(REPO))
    from analysis import feature_spec as fs  # feature registry: the single source of feature names

    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    feat_p = lanl / "tv4" / "features_user_hour.parquet"
    logon_proc_glob = data / "curated" / "tv6" / "logon_proc" / "day=*" / "*.parquet"
    out_dir = data / "curated" / "tv6" / "b3"
    tmp_dir = data / "curated" / "tv6" / "b3.__tmp__"
    rep = Path(args.reports)
    if not feat_p.is_file():
        sys.exit(f"missing {feat_p}: run analysis/run_features.py first")
    if out_dir.exists() and not args.overwrite:
        sys.exit(f"{out_dir} exists; pass --overwrite to replace it")

    checks: list[dict] = []

    def check(cid: str, name: str, ok: bool, value, expect, warn: bool = False) -> None:
        status = "PASS" if ok else ("WARN" if warn else "FAIL")
        checks.append({"id": cid, "check": name, "status": status, "value": value, "expect": expect})
        print(f"{cid} {status}: {name}: {value} (expect {expect})")

    con = duckdb.connect()
    con.execute(f"SET threads={int(args.threads)}")
    con.execute(f"CREATE VIEW feat AS SELECT * FROM read_parquet({q(feat_p)})")
    con.execute(f"CREATE VIEW logon_proc AS SELECT * FROM read_parquet({q(logon_proc_glob)}, hive_partitioning = true)")

    # ---- K1 feature table ---------------------------------------------------------------------------
    cols = [r[0] for r in con.execute("DESCRIBE feat").fetchall()]
    missing = fs.validate_columns(cols, "user_hour")
    n_feat, d_lo, d_hi = con.execute("SELECT count(*), min(day), max(day) FROM feat").fetchone()
    check("K1", "features_user_hour has the registry schema", not missing,
          f"{n_feat:,} rows, days {d_lo}..{d_hi}, missing cols {missing}", "no missing columns")

    # ---- K2 proc features, 1:1 join ---------------------------------------------------------------
    t0 = time.time()
    create_proc_table(con)
    n_proc = con.execute("SELECT count(*) FROM proc_uh").fetchone()[0]
    only_feat, only_proc, both = con.execute("""
        SELECT sum(CASE WHEN p.src_user IS NULL THEN 1 ELSE 0 END),
               sum(CASE WHEN t.user_id IS NULL THEN 1 ELSE 0 END),
               sum(CASE WHEN t.user_id IS NOT NULL AND p.src_user IS NOT NULL THEN 1 ELSE 0 END)
        FROM feat t FULL OUTER JOIN proc_uh p ON t.user_id = p.src_user AND t.hour_bin = p.hour
    """).fetchone()
    check("K2", "proc features join features_user_hour 1:1 on (user_id, hour_bin)",
          only_feat == 0 and only_proc == 0 and both == n_feat,
          f"features {n_feat:,}, proc {n_proc:,}, matched {both:,}, only features {only_feat}, only proc {only_proc}",
          "all rows matched, none left over")
    # both tables count logons, so they must agree on every user-hour
    n_logon_diff = con.execute("""
        SELECT count(*) FROM feat t JOIN proc_uh p ON t.user_id = p.src_user AND t.hour_bin = p.hour
        WHERE t.n_logon_success <> p.n_logons_remote
    """).fetchone()[0]
    check("K3", "same logon count per user-hour in features_user_hour (n_logon_success) and logon_proc (n_logons_remote)",
          n_logon_diff == 0, f"{n_logon_diff:,} user-hours differ", 0)

    feat_names = [f.name for f in fs.get_feature_defs("user_hour", "full")]
    df = joined_frame(con, feat_names)
    print(f"loaded {len(df):,} joined user-hours ({time.time() - t0:.1f}s)")

    # ---- K4 registry features complete; K5 proc ranges --------------------------------------------
    bad = {c: int((~np.isfinite(df[c].to_numpy(dtype="float64"))).sum()) for c in feat_names}
    bad = {c: v for c, v in bad.items() if v}
    check("K4", "registry features have no NULL/NaN/Inf", not bad, bad or "none", "none")
    uncovered = df["n_logons_covered"].eq(0)
    proc_null = df[list(PROC_FEATURES)].isna()
    nd = df["proc_n_dst_new"]
    ranges_ok = bool(
        proc_null.all(axis=1).eq(uncovered).all()
        and df["proc_share_new"].dropna().between(0, 1).all()
        and df["proc_max_rarity"].dropna().between(0, 4).all()
        and (nd.dropna() <= df.loc[nd.notna(), "n_dst_hosts"]).all()
    )
    check("K5", "proc features NULL exactly when no logon in the hour is covered; values in range",
          ranges_ok, f"uncovered user-hours {uncovered.sum():,} ({uncovered.mean():.2%})",
          "share in [0,1], rarity 0..4, new-process hosts <= n_dst_hosts")

    # ---- model inputs -----------------------------------------------------------------------------
    specs, tf = model_specs(fs), transforms(fs)
    forbidden = sorted({c for cols_ in specs.values() for c in cols_} & set(fs.FORBIDDEN_SCORING_COLS))
    check("K6", "no host or user ID among model inputs", not forbidden, forbidden or "none", "none")
    mats = model_matrices(df, specs, tf)

    days = df["day"].to_numpy()
    day_start = {d: int(np.searchsorted(days, d, "left")) for d in range(1, int(days.max()) + 2)}
    last_day = int(days.max())
    score_days = list(range(args.first_day, last_day + 1))

    # ---- causal rolling fits ----------------------------------------------------------------------
    scores = {(m, s): np.full(len(df), np.nan, dtype=np.float64) for m in specs for s in seeds}
    fits, causal_ok = [], True
    t_fit = time.time()
    for d in score_days:
        lo_d = max(1, d - args.train_days)
        tr = slice(day_start[lo_d], day_start[d])
        sc = slice(day_start[d], day_start[d + 1])
        tr_days = days[tr]
        causal_ok &= bool(len(tr_days) and tr_days.max() <= d - 1 and tr_days.min() >= lo_d)
        for m, X in mats.items():
            for s in seeds:
                t1 = time.time()
                model = forest(s, args.n_estimators, args.max_samples, args.threads)
                model.fit(X[tr])
                scores[(m, s)][sc] = -model.score_samples(X[sc])  # IF anomaly score s(x) in (0, 1]
                fits.append({"day": d, "model": m, "seed": s, "train_days": f"{lo_d}..{d - 1}",
                             "n_train": int(tr.stop - tr.start), "n_scored": int(sc.stop - sc.start),
                             "seconds": round(time.time() - t1, 2)})
        print(f"day {d}: trained on days {lo_d}..{d - 1} ({tr.stop - tr.start:,} rows), "
              f"scored {sc.stop - sc.start:,} ({time.time() - t_fit:.0f}s)")
    check("K7", "every fit trained only on days d-7..d-1 before scoring day d", causal_ok,
          f"{len(fits)} fits over days {score_days[0]}..{score_days[-1]}", "all causal")

    # ---- K8 determinism ---------------------------------------------------------------------------
    d_chk = 9 if 9 in score_days else score_days[0]
    lo_d = max(1, d_chk - args.train_days)
    tr, sc = slice(day_start[lo_d], day_start[d_chk]), slice(day_start[d_chk], day_start[d_chk + 1])
    again = IsolationForest(n_estimators=args.n_estimators, max_samples=args.max_samples, contamination="auto",
                            n_jobs=args.threads, random_state=seeds[0]).fit(mats[MAIN_MODEL][tr])
    same = bool(np.array_equal(-again.score_samples(mats[MAIN_MODEL][sc]), scores[(MAIN_MODEL, seeds[0])][sc]))
    check("K8", f"refit of {MAIN_MODEL} on day {d_chk} with seed {seeds[0]} gives identical scores", same,
          same, True)

    # ---- outputs ----------------------------------------------------------------------------------
    keep = df["day"].to_numpy() >= args.first_day
    hour = df.loc[keep, KEYS + CONTEXT + ["n_logons_remote", "n_logons_covered"] + list(PROC_FEATURES)].copy()
    for m in specs:
        hour[f"score_{m}"] = scores[(m, seeds[0])][keep].astype(np.float32)
    score_cols = [f"score_{m}" for m in specs]
    finite = bool(np.isfinite(hour[score_cols].to_numpy()).all())
    in_range = bool(((hour[score_cols] > 0) & (hour[score_cols] <= 1)).all().all())
    check("K9", "scores finite and in (0, 1] on every scored row", finite and in_range,
          f"{len(hour):,} rows scored", f"{int(keep.sum()):,} rows (feature rows on days {args.first_day}..{last_day})")

    hour = hour.reset_index(drop=True)
    g = hour.groupby(["user_id", "day"], sort=False)
    peak = hour.loc[g[f"score_{MAIN_MODEL}"].idxmax()].reset_index(drop=True)
    udays = peak[["user_id", "day", "hour_of_day", "primary_src_comp", "top_dst_comp"]
                 + list(PROC_FEATURES)].rename(columns={"hour_of_day": "peak_hour"})
    agg = g.agg(n_hours=("hour_bin", "size"), n_logons_remote=("n_logons_remote", "sum"),
                n_logons_covered=("n_logons_covered", "sum"),
                **{f"score_{m}": (f"score_{m}", "max") for m in specs}).reset_index()
    udays = agg.merge(udays, on=["user_id", "day"], how="left")
    udays["peak_time_seconds"] = (udays["day"].astype(np.int64) - 1) * DAY_S + udays["peak_hour"].astype(np.int64) * HOUR_S + 1
    udays["proc_coverage"] = udays["n_logons_covered"] / udays["n_logons_remote"]
    udays = udays.sort_values(["day", f"score_{MAIN_MODEL}"], ascending=[True, False]).reset_index(drop=True)

    # every seed per user-hour: the evaluation's catch rule reads the hours, not only the daily max
    seed_hour = df.loc[keep, ["user_id", "day", "hour_of_day"]].reset_index(drop=True)
    for m in specs:
        for s in seeds:
            seed_hour[f"score_{m}_s{s}"] = scores[(m, s)][keep].astype(np.float32)

    all_cols = list(hour.columns) + list(udays.columns) + list(seed_hour.columns)
    leaked = sorted({c for c in all_cols if any(w in c.lower() for w in LABEL_WORDS)})
    check("K10", "no label column in any output", not leaked, leaked or "none", "none")

    failed = [c for c in checks if c["status"] == "FAIL"]
    if failed:
        print(f"{len(failed)} check(s) FAILED; outputs not written")
        return 1

    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)
    hour.to_parquet(tmp_dir / "if_user_hour.parquet", index=False, compression="zstd")
    udays.to_parquet(tmp_dir / "if_user_day.parquet", index=False, compression="zstd")
    seed_hour.to_parquet(tmp_dir / "if_user_hour_seeds.parquet", index=False, compression="zstd")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    tmp_dir.rename(out_dir)

    # ---- reports ----------------------------------------------------------------------------------
    rep.mkdir(parents=True, exist_ok=True)
    with open(rep / "fits.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fits[0]))
        w.writeheader()
        w.writerows(fits)
    (rep / "checks.json").write_text(json.dumps(checks, indent=1, default=str))

    outputs = {}
    for p in sorted(out_dir.glob("*.parquet")):
        n = con.execute(f"SELECT count(*) FROM read_parquet({q(p)})").fetchone()[0]
        outputs[p.name] = {"rows": int(n), "bytes": p.stat().st_size,
                           **({} if args.no_hash else {"sha256": sha256(p)})}
    lp_manifest = REPO / "reports" / "tv6" / "logon_proc" / "manifest.json"
    manifest = {
        "script": "analysis/isolation_forest.py", "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_s": round(time.time() - t_start, 1),
        "versions": {"python": platform.python_version(), "duckdb": duckdb.__version__, "pandas": pd.__version__,
                     "numpy": np.__version__, "scikit-learn": sklearn.__version__},
        "params": {"seeds": seeds, "main_seed": seeds[0], "n_estimators": args.n_estimators,
                   "max_samples": args.max_samples, "contamination": "auto (not used: scores are ranked)",
                   "max_features": 1.0, "bootstrap": False, "train_days": args.train_days,
                   "first_day": args.first_day, "main_model": MAIN_MODEL},
        "models": specs, "transforms": tf,
        "inputs": {
            "features_user_hour": {"path": str(feat_p), "rows": int(n_feat), "bytes": feat_p.stat().st_size,
                                   **({} if args.no_hash else {"sha256": sha256(feat_p)})},
            "scoring_code": {"commit": code_commit(REPO), "feature_spec_sha256": sha256(REPO / "analysis" / "feature_spec.py")},
            "logon_proc": {"glob": str(logon_proc_glob), "manifest_sha256": sha256(lp_manifest) if lp_manifest.is_file() else None},
            "sql": {"if_01_user_hour_proc_features.sql": sha256(SQL_DIR / "if_01_user_hour_proc_features.sql")},
        },
        "outputs": outputs,
    }
    (rep / "manifest.json").write_text(json.dumps(manifest, indent=1))

    cov_day = hour.groupby("day")["n_logons_covered"].sum() / hour.groupby("day")["n_logons_remote"].sum()
    run = {
        "features_user_hour": f"{n_feat:,} user-hours, days {d_lo}..{d_hi} (code {manifest['inputs']['scoring_code']['commit'][:7]})",
        "logon_proc user-hours": f"{n_proc:,}; joined 1:1 on (user_id, hour_bin): {both:,}",
        "user-hours with no covered logon (proc features = 0)": f"{uncovered.mean():.1%}",
        "proc coverage of logons per day": f"min {cov_day.min():.1%}, median {cov_day.median():.1%}, max {cov_day.max():.1%}",
        "fits": f"{len(fits)} ({len(score_days)} days x {len(specs)} models x {len(seeds)} seeds)",
    }
    write_report(rep / "report.md", manifest, checks, run, hour[score_cols], fits)
    n_pass = sum(c["status"] == "PASS" for c in checks)
    print(f"done: {n_pass} PASS, {len(checks) - n_pass} not PASS; {time.time() - t_start:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
