"""Tests for fault injection functions on tiny synthetic Parquet tables in tmp_path.

Never copies LANL rows and never writes to data/ or reports/.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline import check_curated, fault_injection as fi  # noqa: E402


def _write_parquet(path: Path, query: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(path).replace("\\", "/").replace("'", "''")
    with duckdb.connect() as con:
        con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT parquet)")


def _make_sample(out: Path, day: int = 2) -> None:
    t0 = (day - 1) * 86400 + 10
    _write_parquet(
        out / "redteam" / f"day={day}" / "data_0.parquet",
        f"SELECT {t0 + 2}::BIGINT AS time, 'U1@DOM1' AS \"user\", 'C1' AS src_comp, 'C2' AS dst_comp",
    )
    rows = []
    for i in range(100):
        t = t0 + i
        orient = "LogOn" if i < 40 else "LogOff"
        at = "Kerberos" if orient == "LogOn" else "N/A"
        u = "U1@DOM1" if i % 2 == 0 else "U2@DOM1"
        src, dst = ("C1", "C2") if i % 3 != 0 else ("C1", "C1")
        rows.append(f"({t}::BIGINT, '{u}', '{u}', '{src}', '{dst}', '{at}', 'Network', '{orient}', 'Success', {day}::BIGINT)")
    _write_parquet(
        out / "clean" / "auth" / f"day={day}" / "data_0.parquet",
        "SELECT * FROM (VALUES " + ", ".join(rows) + ") AS t(time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, auth_orient, outcome, day)",
    )
    _write_parquet(
        out / "flows" / f"day={day}" / "data_0.parquet",
        f"SELECT {t0}::BIGINT AS time, 1::BIGINT AS duration, 'C1' AS src_comp, 'N10' AS src_port, "
        f"'C2' AS dst_comp, '445' AS dst_port, 6::INTEGER AS protocol, 2::BIGINT AS packets, 100::BIGINT AS bytes",
    )
    _write_parquet(
        out / "curated" / "flow_coverage.parquet",
        f"SELECT {day}::BIGINT AS day, 1::BIGINT AS flow_rows, 1.0::DOUBLE AS ratio_to_full_day, 'full' AS flow_coverage",
    )
    _write_parquet(
        out / "curated" / "edge_day" / f"day={day}" / "data_0.parquet",
        f"""SELECT {day}::BIGINT AS day, src_user, src_comp, dst_comp, (src_comp = dst_comp) AS is_local,
                   count(*)::BIGINT AS n_logon,
                   count(*) FILTER (WHERE auth_type = 'NTLM')::BIGINT AS n_ntlm,
                   min(time)::BIGINT AS first_time, max(time)::BIGINT AS last_time
            FROM read_parquet('{str(out / "clean" / "auth" / f"day={day}" / "data_0.parquet").replace("'", "''")}')
            WHERE auth_orient = 'LogOn'
            GROUP BY src_user, src_comp, dst_comp""",
    )
    _write_parquet(
        out / "curated" / "host_day" / f"day={day}" / "data_0.parquet",
        f"""SELECT {day}::BIGINT AS day, 'C1' AS host, 1::BIGINT AS n_logon_out, 1::BIGINT AS n_dst_hosts,
                   1::BIGINT AS n_users_out, 0::BIGINT AS n_logon_in, 0::BIGINT AS n_src_hosts_in,
                   0::BIGINT AS n_users_in, 1::BIGINT AS n_flows_out, 1::BIGINT AS fanout_smb_rpc, 'full' AS flow_coverage""",
    )
    _write_parquet(
        out / "curated" / "edge.parquet",
        f"""SELECT src_user, src_comp, dst_comp, is_local,
                   min(first_time)::BIGINT AS first_time, min(day)::BIGINT AS first_day,
                   max(day)::BIGINT AS last_day, 1::BIGINT AS n_days,
                   sum(n_logon)::BIGINT AS n_logon, sum(n_ntlm)::BIGINT AS n_ntlm
            FROM read_parquet('{str(out / "curated" / "edge_day" / f"day={day}" / "data_0.parquet").replace("'", "''")}')
            GROUP BY src_user, src_comp, dst_comp, is_local""",
    )
    _write_parquet(
        out / "curated" / "dim_user.parquet",
        f"""SELECT src_user, 'DOM1' AS domain, {day}::BIGINT AS first_day, {day}::BIGINT AS last_day,
                   1::BIGINT AS n_active_days, sum(n_logon)::BIGINT AS n_logon,
                   coalesce(sum(n_logon) FILTER (WHERE NOT is_local), 0)::BIGINT AS n_logon_remote,
                   1::BIGINT AS n_src_hosts, 1::BIGINT AS n_dst_hosts, sum(n_ntlm)::BIGINT AS n_ntlm
            FROM read_parquet('{str(out / "curated" / "edge_day" / f"day={day}" / "data_0.parquet").replace("'", "''")}')
            GROUP BY src_user""",
    )
    _write_parquet(
        out / "curated" / "dim_host.parquet",
        f"""SELECT 'C1' AS host, {day}::BIGINT AS first_day, {day}::BIGINT AS last_day, 1::BIGINT AS n_active_days,
                   0::BIGINT AS n_logon_in, 0::BIGINT AS n_users_in, 0::BIGINT AS n_src_hosts_in,
                   1::BIGINT AS n_logon_out, 1::BIGINT AS n_users_out, 1::BIGINT AS n_dst_hosts,
                   0::BIGINT AS n_logon_local, true AS in_auth, true AS in_flows, 'workstation' AS role""",
    )


def _scalar(path: Path, expr: str):
    escaped = str(path).replace("\\", "/").replace("'", "''")
    with duckdb.connect() as con:
        return con.execute(f"SELECT {expr} FROM read_parquet('{escaped}')").fetchone()[0]


def _test_clean_fault_functions(tmp_path: Path):
    base = tmp_path / "base"
    _make_sample(base)
    cpath = lambda d: d / "clean" / "auth" / "day=2" / "data_0.parquet"  # noqa: E731

    def clone(name: str) -> Path:
        dst = tmp_path / name
        shutil.copytree(base, dst)
        return dst

    # F01 duplicate rows
    d = clone("f01")
    fi.fault_duplicate_clean_rows(d, 2, 42)
    assert _scalar(cpath(d), "count(*)") == 110

    # F02 '?' outside LogOn
    d = clone("f02")
    fi.fault_question_outside_logon(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE auth_type = '?' AND auth_orient <> 'LogOn')") == 50

    # F03 machine account
    d = clone("f03")
    fi.fault_machine_account_row(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE src_user LIKE '%$@%')") == 1

    # F04 SYSTEM account
    d = clone("f04")
    fi.fault_system_account_row(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE src_user LIKE 'SYSTEM@%')") == 1

    # F05 Failure row
    d = clone("f05")
    fi.fault_failure_row(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE outcome = 'Fail')") == 1

    # F06 truncated auth_type
    d = clone("f06")
    fi.fault_truncated_auth_type(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE auth_type = 'MICROSOFT_AUTHENTICATION_PACKA')") == 1

    # F07 missing day partition
    d = clone("f07")
    fi.fault_missing_day_partition(d, 2, 42)
    assert not (d / "clean" / "auth" / "day=2").exists()

    # F08 renamed column
    d = clone("f08")
    fi.fault_renamed_column(d, 2, 42)
    with duckdb.connect() as con:
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{cpath(d)}')").fetchall()]
    assert "auth_orient" not in cols and "event_kind" in cols

    # F10 time inconsistent with day
    d = clone("f10")
    fi.fault_time_inconsistent_day(d, 2, 42)
    assert _scalar(cpath(d), "count(*) FILTER (WHERE day <> (time - 1) // 86400 + 1)") == 10

    # F11 dropped redteam step
    d = clone("f11")
    before = _scalar(cpath(d), "count(*)")
    fi.fault_dropped_redteam_step(d, 2, 42)
    assert _scalar(cpath(d), "count(*)") == before - 1

    # F12 silent 1% delete is deterministic with seed
    d1, d2 = clone("f12a"), clone("f12b")
    fi.fault_silent_delete_1pct(d1, 2, 42)
    fi.fault_silent_delete_1pct(d2, 2, 42)
    assert _scalar(cpath(d1), "count(*)") == 99
    assert cpath(d1).read_bytes() == cpath(d2).read_bytes()


def _test_curated_fault_functions_and_k27(tmp_path: Path):
    base = tmp_path / "base"
    _make_sample(base)

    def clone(name: str) -> Path:
        dst = tmp_path / name
        shutil.copytree(base, dst)
        return dst

    # Clean sample passes K27.
    k_clean = {r["id"]: r["status"] for r in check_curated.run_checks(base, days=[2], verbose=False)}
    assert k_clean["K27"] == "PASS"

    # F09 changed column type
    d = clone("f09")
    fi.fault_changed_column_type(d, 2, 42)
    with duckdb.connect() as con:
        types = dict(
            (r[0], r[1])
            for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{d / 'curated' / 'edge.parquet'}')").fetchall()
        )
    assert types["n_logon"] == "DOUBLE"

    # F13 off-by-one n_logon
    d = clone("f13")
    before_sum = _scalar(base / "curated" / "edge.parquet", "sum(n_logon)")
    fi.fault_edge_n_logon_off_by_one(d, 2, 42)
    assert _scalar(d / "curated" / "edge.parquet", "sum(n_logon)") == before_sum + 1

    # F14 duplicate edge key
    d = clone("f14")
    before_n = _scalar(base / "curated" / "edge.parquet", "count(*)")
    fi.fault_duplicate_edge_key(d, 2, 42)
    assert _scalar(d / "curated" / "edge.parquet", "count(*)") == before_n + 1

    # F15 post-manifest tamper keeps row count identical
    d = clone("f15")
    ed = d / "curated" / "edge_day" / "day=2" / "data_0.parquet"
    before_n = _scalar(ed, "count(*)")
    before_bytes = ed.read_bytes()
    fi.fault_post_manifest_tamper(d, 2, 42)
    assert _scalar(ed, "count(*)") == before_n
    assert ed.read_bytes() != before_bytes

    # F16 is_local flipped -> caught by K27
    d = clone("f16")
    fi.fault_edge_is_local_flipped(d, 2, 42)
    assert _scalar(d / "curated" / "edge.parquet", "count(*) FILTER (WHERE is_local IS DISTINCT FROM (src_comp = dst_comp))") == 1
    k_res = {r["id"]: r["status"] for r in check_curated.run_checks(d, days=[2], verbose=False)}
    assert k_res["K27"] == "FAIL"


class FaultInjectionTests(unittest.TestCase):
    """The checks above, run by the team's runner (python -m unittest discover -s tests); pytest runs them
    too. Each gets its own temporary folder, as pytest's tmp_path gave."""

    def test_clean_fault_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_clean_fault_functions(Path(tmp))

    def test_curated_fault_functions_and_k27(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_curated_fault_functions_and_k27(Path(tmp))


if __name__ == "__main__":
    unittest.main()
