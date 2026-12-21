"""Tests for TV3 data contracts, manifests, check runners, and layer verification.

Uses tiny synthetic Parquet tables in tmp_path only (no LANL rows). Never writes
to the repo's reports/ or data/ directories.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline import check_clean, check_curated, contract, layer_manifest, verify_layer  # noqa: E402

PYTHON = sys.executable


def _write_parquet(path: Path, query: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(path).replace("\\", "/").replace("'", "''")
    with duckdb.connect() as con:
        con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT parquet)")


def _build_synthetic_raw(out: Path, include_optional: bool = True) -> None:
    """Create a 2-day synthetic raw dataset with fictional IDs U1/U2 and C1/C2/C3."""
    # Day 1: human LogOn (Kerberos + NTLM), LogOff with '?', truncated MSV1_0, machine account, Fail row.
    _write_parquet(
        out / "auth" / "day=1" / "data_0.parquet",
        """SELECT * FROM (VALUES
            (10::BIGINT, 'U1@DOM1', 'U1@DOM1', 'C1', 'C2', 'Kerberos', 'Network', 'LogOn', 'Success'),
            (20::BIGINT, 'U1@DOM1', 'U1@DOM1', 'C1', 'C2', 'NTLM', 'Network', 'LogOn', 'Success'),
            (30::BIGINT, 'U1@DOM1', 'U1@DOM1', 'C1', 'C2', '?', 'Network', 'LogOff', 'Success'),
            (40::BIGINT, 'U2@DOM1', 'U2@DOM1', 'C2', 'C3', 'MICROSOFT_AUTHENTICATION_PACKA', 'Interactive', 'LogOn', 'Success'),
            (50::BIGINT, 'C9$@DOM1', 'C9$@DOM1', 'C9', 'C2', 'Kerberos', 'Network', 'LogOn', 'Success'),
            (60::BIGINT, 'U1@DOM1', 'U1@DOM1', 'C1', 'C2', 'NTLM', 'Network', 'LogOn', 'Fail')
        ) AS t(time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome)""",
    )
    # Day 2: human LogOn (matches redteam) and local LogOn.
    _write_parquet(
        out / "auth" / "day=2" / "data_0.parquet",
        """SELECT * FROM (VALUES
            (86410::BIGINT, 'U1@DOM1', 'U1@DOM1', 'C1', 'C3', 'NTLM', 'Network', 'LogOn', 'Success'),
            (86420::BIGINT, 'U2@DOM1', 'U2@DOM1', 'C2', 'C2', 'Kerberos', 'Interactive', 'LogOn', 'Success'),
            (86430::BIGINT, 'SYSTEM@C1', 'SYSTEM@C1', 'C1', 'C1', '?', '?', 'TGS', 'Success')
        ) AS t(time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome)""",
    )
    # Flows on day 1 and day 2 (include port 445 and port 80).
    _write_parquet(
        out / "flows" / "day=1" / "data_0.parquet",
        """SELECT * FROM (VALUES
            (15::BIGINT, 1::BIGINT, 'C1', 'N100', 'C2', '445', 6::INTEGER, 10::BIGINT, 500::BIGINT),
            (25::BIGINT, 2::BIGINT, 'C1', 'N101', 'C3', '80', 6::INTEGER, 5::BIGINT, 200::BIGINT)
        ) AS t(time, duration, src_comp, src_port, dst_comp, dst_port, protocol, packets, bytes)""",
    )
    _write_parquet(
        out / "flows" / "day=2" / "data_0.parquet",
        """SELECT * FROM (VALUES
            (86415::BIGINT, 1::BIGINT, 'C1', 'N102', 'C3', '135', 6::INTEGER, 8::BIGINT, 400::BIGINT)
        ) AS t(time, duration, src_comp, src_port, dst_comp, dst_port, protocol, packets, bytes)""",
    )
    if include_optional:
        _write_parquet(
            out / "dns" / "day=1" / "data_0.parquet",
            "SELECT 12::BIGINT AS time, 'C1' AS src_comp, 'C2' AS resolved_comp",
        )
        _write_parquet(
            out / "dns" / "day=2" / "data_0.parquet",
            "SELECT 86412::BIGINT AS time, 'C1' AS src_comp, 'C3' AS resolved_comp",
        )
        _write_parquet(
            out / "proc" / "day=1" / "data_0.parquet",
            "SELECT 14::BIGINT AS time, 'U1@DOM1' AS \"user\", 'C2' AS comp, 'P1' AS proc, 'Start' AS start_end",
        )
        _write_parquet(
            out / "proc" / "day=2" / "data_0.parquet",
            "SELECT 86414::BIGINT AS time, 'U1@DOM1' AS \"user\", 'C3' AS comp, 'P2' AS proc, 'Start' AS start_end",
        )
        _write_parquet(
            out / "redteam" / "day=2" / "data_0.parquet",
            "SELECT 86410::BIGINT AS time, 'U1@DOM1' AS \"user\", 'C1' AS src_comp, 'C3' AS dst_comp",
        )


def _run_pipeline(out: Path, lineage_dir: Path, days: str | None = None) -> None:
    cmd_clean = [
        PYTHON,
        str(REPO_ROOT / "pipeline" / "run_clean_auth.py"),
        "--out",
        str(out),
        "--lineage-dir",
        str(lineage_dir),
    ]
    cmd_cur = [
        PYTHON,
        str(REPO_ROOT / "pipeline" / "run_curated.py"),
        "--out",
        str(out),
        "--lineage-dir",
        str(lineage_dir),
    ]
    if days:
        cmd_clean.extend(["--days", days])
        cmd_cur.extend(["--days", days])
    subprocess.run(cmd_clean, check=True, capture_output=True, text=True)
    subprocess.run(cmd_cur, check=True, capture_output=True, text=True)


def _write_checks_via_cli(out: Path, layer: str, checks_path: Path, days: str | None = None) -> subprocess.CompletedProcess:
    script = "check_clean.py" if layer == "clean" else "check_curated.py"
    cmd = [PYTHON, str(REPO_ROOT / "pipeline" / script), "--out", str(out), "--json", str(checks_path)]
    if days:
        cmd.extend(["--days", days])
    return subprocess.run(cmd, capture_output=True, text=True)


def _test_contract_definitions_and_sql_isolation():
    assert set(contract.LAYERS) == {"clean", "curated"}
    assert set(contract.CLEAN_TABLES) == {"auth"}
    assert set(contract.CURATED_TABLES) == {
        "flow_coverage",
        "edge_day",
        "host_day",
        "edge",
        "dim_user",
        "dim_host",
    }

    clean_sql = [p.name for p in contract.rule_sql_files("clean")]
    curated_sql = [p.name for p in contract.rule_sql_files("curated")]
    assert clean_sql == [
        "auth_01_filter_human.sql",
        "auth_02_na_by_event.sql",
        "auth_03_merge_auth_type.sql",
        "auth_04_dedupe.sql",
    ]
    assert curated_sql == [
        "00_flow_coverage.sql",
        "01_edge_day.sql",
        "02_host_day.sql",
        "03_edge.sql",
        "04_dim_user.sql",
        "05_dim_host.sql",
    ]
    with unittest.TestCase().assertRaises(ValueError):
        contract.rule_sql_files("unknown")


def _test_manifest_build_determinism_and_no_abs_paths(tmp_path: Path):
    out = tmp_path / "data"
    lineage = tmp_path / "lineage"
    _build_synthetic_raw(out)
    _run_pipeline(out, lineage)

    clean_m = json.loads((out / "clean" / "_manifest.json").read_text(encoding="utf-8"))
    cur_m = json.loads((out / "curated" / "_manifest.json").read_text(encoding="utf-8"))

    assert clean_m["layer"] == "clean"
    assert clean_m["tables"]["auth"]["rows_by_day"] == {"1": 4, "2": 2}
    assert clean_m["tables"]["auth"]["total_rows"] == 6
    assert len(clean_m["rules_sql"]) == 4

    assert cur_m["layer"] == "curated"
    assert cur_m["upstream"]["clean_manifest_fingerprint"] == clean_m["fingerprint"]
    assert cur_m["tables"]["edge_day"]["rows_by_day"] == {"1": 2, "2": 2}
    assert len(cur_m["rules_sql"]) == 6

    # Re-running --manifest-only must keep the fingerprint identical.
    subprocess.run(
        [PYTHON, str(REPO_ROOT / "pipeline" / "run_clean_auth.py"), "--out", str(out), "--manifest-only", "--lineage-dir", str(lineage)],
        check=True,
    )
    clean_m2 = json.loads((out / "clean" / "_manifest.json").read_text(encoding="utf-8"))
    assert clean_m2["fingerprint"] == clean_m["fingerprint"]

    # Counts-only lineage copies omit per-file details and contain no absolute path.
    for name in ("clean_manifest.json", "curated_manifest.json"):
        text = (lineage / name).read_text(encoding="utf-8")
        assert str(tmp_path) not in text
        assert "/home/" not in text
        parsed = json.loads(text)
        for tinfo in parsed["tables"].values():
            assert "files" not in tinfo


def _test_checks_pass_shape_and_days_scoping(tmp_path: Path):
    out = tmp_path / "data"
    lineage = tmp_path / "lineage"
    _build_synthetic_raw(out)
    _run_pipeline(out, lineage)

    clean_res = check_clean.run_checks(out, verbose=False)
    assert [r["id"] for r in clean_res] == [f"C{i:02d}" for i in range(1, 32)]
    for r in clean_res:
        assert set(r) == {"id", "check", "status", "value", "expect"}
        assert r["status"] == "PASS", f"{r['id']} failed: {r['value']}"

    cur_res = check_curated.run_checks(out, verbose=False)
    assert [r["id"] for r in cur_res] == [f"K{i:02d}" for i in range(1, 28)]
    for r in cur_res:
        assert set(r) == {"id", "check", "status", "value", "expect"}
        assert r["status"] == "PASS", f"{r['id']} failed: {r['value']}"

    # --days 1 on a 2-day dataset: redteam (only day 2) is SKIP in clean; whole-period checks SKIP in curated.
    clean_d1 = {r["id"]: r["status"] for r in check_clean.run_checks(out, days="1", verbose=False)}
    assert clean_d1["C15"] == "SKIP"
    assert clean_d1["C28"] == "SKIP"
    assert clean_d1["C02"] == "PASS"

    cur_d1 = {r["id"]: r["status"] for r in check_curated.run_checks(out, days="1", verbose=False)}
    for cid in ("K08", "K09", "K10", "K11", "K12", "K13"):
        assert cur_d1[cid] == "SKIP"
    assert cur_d1["K07"] == "PASS"
    assert cur_d1["K14"] == "PASS"
    assert cur_d1["K26"] == "PASS"

    # A 1-day-only dataset built with --days 2 runs ALL 26 curated checks without skipping.
    out_one = tmp_path / "one_day"
    _build_synthetic_raw(out_one, include_optional=False)
    _run_pipeline(out_one, lineage, days="2")
    cur_one = {r["id"]: r["status"] for r in check_curated.run_checks(out_one, days="2", verbose=False)}
    assert all(status == "PASS" for status in cur_one.values()), cur_one


def _test_checks_catch_injected_faults(tmp_path: Path):
    out = tmp_path / "data"
    lineage = tmp_path / "lineage"
    _build_synthetic_raw(out)
    _run_pipeline(out, lineage)

    # Inject Fail, machine account, and duplicate into clean/auth/day=1.
    bad_clean = out / "clean" / "auth" / "day=1" / "data_0.parquet"
    tmp_p = tmp_path / "bad_clean.parquet"
    with duckdb.connect() as con:
        con.execute(f"""
            COPY (
                SELECT * FROM read_parquet('{str(bad_clean).replace("'", "''")}')
                UNION ALL
                (SELECT time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome, day
                 FROM read_parquet('{str(bad_clean).replace("'", "''")}') LIMIT 1)
                UNION ALL
                SELECT 11::BIGINT, 'C7$@DOM1', 'C7$@DOM1', 'C7', 'C2', 'Kerberos', 'Network', 'LogOn', 'Fail', 1::BIGINT
            ) TO '{str(tmp_p).replace("'", "''")}' (FORMAT parquet)
        """)
    shutil.move(str(tmp_p), str(bad_clean))

    c_status = {r["id"]: r["status"] for r in check_clean.run_checks(out, days="1", verbose=False)}
    assert c_status["C02"] == "FAIL"
    assert c_status["C04"] == "FAIL"
    assert c_status["C05"] == "FAIL"
    assert c_status["C14"] == "FAIL"

    # Reset clean and inject duplicate key + altered n_logon into curated/edge_day/day=2.
    bad_edge_day = out / "curated" / "edge_day" / "day=2" / "data_0.parquet"
    tmp_e = tmp_path / "bad_edge.parquet"
    with duckdb.connect() as con:
        con.execute(f"""
            COPY (
                SELECT * FROM read_parquet('{str(bad_edge_day).replace("'", "''")}')
                UNION ALL
                (SELECT * FROM read_parquet('{str(bad_edge_day).replace("'", "''")}') LIMIT 1)
            ) TO '{str(tmp_e).replace("'", "''")}' (FORMAT parquet)
        """)
    shutil.move(str(tmp_e), str(bad_edge_day))

    k_status = {r["id"]: r["status"] for r in check_curated.run_checks(out, days="2", verbose=False)}
    assert k_status["K02"] == "FAIL"
    assert k_status["K07"] == "FAIL"

    # Rename a column in dim_host -> K26 must FAIL without crashing.
    bad_dim_host = out / "curated" / "dim_host.parquet"
    tmp_h = tmp_path / "bad_host.parquet"
    with duckdb.connect() as con:
        con.execute(f"""
            COPY (
                SELECT * EXCLUDE (role), role AS host_role
                FROM read_parquet('{str(bad_dim_host).replace("'", "''")}')
            ) TO '{str(tmp_h).replace("'", "''")}' (FORMAT parquet)
        """)
    shutil.move(str(tmp_h), str(bad_dim_host))
    k_status2 = {r["id"]: r["status"] for r in check_curated.run_checks(out, verbose=False)}
    assert k_status2["K26"] == "FAIL"
    assert k_status2["K25"] == "FAIL"


def _test_verify_layer_all_four_states(tmp_path: Path):
    out = tmp_path / "data"
    lineage = tmp_path / "lineage"
    clean_checks = tmp_path / "clean_checks.json"
    cur_checks = tmp_path / "curated_checks.json"
    _build_synthetic_raw(out)

    # UNVERIFIED when manifest and checks.json are missing.
    res = verify_layer.verify(out, "clean", checks_path=clean_checks)
    assert res["status"] == "UNVERIFIED"

    _run_pipeline(out, lineage)
    # Still UNVERIFIED before checks.json exists.
    assert verify_layer.verify(out, "clean", checks_path=clean_checks)["status"] == "UNVERIFIED"

    assert _write_checks_via_cli(out, "clean", clean_checks).returncode == 0
    assert _write_checks_via_cli(out, "curated", cur_checks).returncode == 0

    # VERIFIED for both layers.
    v_clean = verify_layer.verify(out, "clean", checks_path=clean_checks)
    v_cur = verify_layer.verify(out, "curated", checks_path=cur_checks)
    assert v_clean["status"] == "VERIFIED", v_clean["reasons"]
    assert v_cur["status"] == "VERIFIED", v_cur["reasons"]

    # CLI exit 0 on VERIFIED.
    cli_ok = subprocess.run(
        [PYTHON, str(REPO_ROOT / "pipeline" / "verify_layer.py"), "--out", str(out), "--layer", "curated", "--checks-json", str(cur_checks)],
        capture_output=True,
        text=True,
    )
    assert cli_ok.returncode == 0

    # FAILED when manifest matches live files but one check has status FAIL.
    failing_checks = tmp_path / "failing_checks.json"
    cdata = json.loads(cur_checks.read_text(encoding="utf-8"))
    cdata["checks"][0]["status"] = "FAIL"
    failing_checks.write_text(json.dumps(cdata), encoding="utf-8")
    v_fail = verify_layer.verify(out, "curated", checks_path=failing_checks)
    assert v_fail["status"] == "FAILED"
    assert v_fail["diffs"]["failed_checks"] == ["K01"]

    # STALE when checks.json fingerprint does not match manifest.
    bad_fp_checks = tmp_path / "bad_fp_checks.json"
    cdata2 = json.loads(cur_checks.read_text(encoding="utf-8"))
    cdata2["manifest_fingerprint"] = "0" * 64
    bad_fp_checks.write_text(json.dumps(cdata2), encoding="utf-8")
    v_fp = verify_layer.verify(out, "curated", checks_path=bad_fp_checks)
    assert v_fp["status"] == "STALE"
    assert v_fp["diffs"]["checks_manifest_mismatch"] is True

    # STALE when a curated day file is rewritten with SAME row count but changed value.
    ed2 = out / "curated" / "edge_day" / "day=2" / "data_0.parquet"
    ed2_bak = tmp_path / "ed2_bak.parquet"
    shutil.copy2(ed2, ed2_bak)
    tmp_ed = tmp_path / "ed2_mod.parquet"
    with duckdb.connect() as con:
        con.execute(f"""
            COPY (
                SELECT day, src_user, src_comp, dst_comp, is_local, n_logon + 1 AS n_logon, n_ntlm, first_time, last_time
                FROM read_parquet('{str(ed2).replace("'", "''")}')
            ) TO '{str(tmp_ed).replace("'", "''")}' (FORMAT parquet)
        """)
    shutil.move(str(tmp_ed), str(ed2))
    v_same_rows = verify_layer.verify(out, "curated", checks_path=cur_checks)
    assert v_same_rows["status"] == "STALE"
    assert v_same_rows["diffs"]["tables"]["edge_day"]["days_changed"] == [2]

    # CLI exit 1 on STALE.
    cli_stale = subprocess.run(
        [PYTHON, str(REPO_ROOT / "pipeline" / "verify_layer.py"), "--out", str(out), "--layer", "curated", "--checks-json", str(cur_checks)],
        capture_output=True,
        text=True,
    )
    assert cli_stale.returncode == 1

    # Restore day 2, then remove day=2 folder -> STALE with days_removed [2].
    shutil.copy2(ed2_bak, ed2)
    assert verify_layer.verify(out, "curated", checks_path=cur_checks)["status"] == "VERIFIED"
    shutil.rmtree(out / "curated" / "edge_day" / "day=2")
    v_rm = verify_layer.verify(out, "curated", checks_path=cur_checks)
    assert v_rm["status"] == "STALE"
    assert v_rm["diffs"]["tables"]["edge_day"]["days_removed"] == [2]

    # Restore day 2, then modify upstream clean/auth without rewriting clean/_manifest.json -> curated STALE.
    (out / "curated" / "edge_day" / "day=2").mkdir(parents=True)
    shutil.copy2(ed2_bak, ed2)
    c2 = out / "clean" / "auth" / "day=2" / "data_0.parquet"
    tmp_c = tmp_path / "c2_mod.parquet"
    with duckdb.connect() as con:
        con.execute(f"""
            COPY (
                SELECT * FROM read_parquet('{str(c2).replace("'", "''")}') LIMIT 1
            ) TO '{str(tmp_c).replace("'", "''")}' (FORMAT parquet)
        """)
    shutil.move(str(tmp_c), str(c2))
    v_up = verify_layer.verify(out, "curated", checks_path=cur_checks)
    assert v_up["status"] == "STALE"
    assert v_up["diffs"]["upstream_changed"] is True


class ContractTests(unittest.TestCase):
    """The checks above, run by the team's runner (python -m unittest discover -s tests); pytest runs them
    too. Each gets its own temporary folder, as pytest's tmp_path gave."""

    def test_contract_definitions_and_sql_isolation(self):
        _test_contract_definitions_and_sql_isolation()

    def test_manifest_build_determinism_and_no_abs_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_manifest_build_determinism_and_no_abs_paths(Path(tmp))

    def test_checks_pass_shape_and_days_scoping(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_checks_pass_shape_and_days_scoping(Path(tmp))

    def test_checks_catch_injected_faults(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_checks_catch_injected_faults(Path(tmp))

    def test_verify_layer_all_four_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_verify_layer_all_four_states(Path(tmp))


if __name__ == "__main__":
    unittest.main()
