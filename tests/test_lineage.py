"""Tests for the lineage specification and build_lineage status logic."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline import build_lineage as bl, layer_manifest, lineage_spec as ls  # noqa: E402


def _test_lineage_spec_integrity():
    ids = [n.id for n in ls.NODES]
    assert len(ids) == len(set(ids)), "duplicate node IDs"
    valid_owners = {"TV1", "TV2", "TV3", "TV4", "TV5", "TV6"}
    for node in ls.NODES:
        assert node.layer in ls.LAYERS
        assert node.owner in valid_owners
        assert (REPO_ROOT / node.builder).is_file(), f"missing builder for {node.id}: {node.builder}"
        if node.tv6_manifest:
            assert (REPO_ROOT / node.tv6_manifest).is_file(), node.tv6_manifest
        if node.tv6_checks:
            assert (REPO_ROOT / node.tv6_checks).is_file(), node.tv6_checks

    # Every edge references declared nodes and forms a DAG (no cycles).
    adj: dict[str, list[str]] = {n.id: [] for n in ls.NODES}
    for edge in ls.EDGES:
        assert edge.src in ls.NODE_BY_ID, edge.src
        assert edge.dst in ls.NODE_BY_ID, edge.dst
        adj[edge.src].append(edge.dst)

    state: dict[str, int] = {}

    def dfs(u: str) -> None:
        state[u] = 1
        for v in adj[u]:
            assert state.get(v, 0) != 1, f"cycle detected involving {u} -> {v}"
            if state.get(v, 0) == 0:
                dfs(v)
        state[u] = 2

    for nid in adj:
        if state.get(nid, 0) == 0:
            dfs(nid)


def _test_lineage_edges_match_real_consumer_code():
    """Verify every consumer file in lineage_spec references its declared token."""
    for edge in ls.EDGES:
        consumer = REPO_ROOT / edge.consumer_file
        assert consumer.is_file(), f"missing consumer_file: {edge.consumer_file}"
        text = consumer.read_text(encoding="utf-8", errors="ignore")
        assert edge.expected_token in text, (
            f"stale edge {edge.src} -> {edge.dst}: token {edge.expected_token!r} "
            f"not found in {edge.consumer_file}"
        )


def _write_pq(path: Path, query: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(path).replace("\\", "/").replace("'", "''")
    with duckdb.connect() as con:
        con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT parquet)")


def _test_build_lineage_statuses_and_stale_upstream(tmp_path: Path):
    out = tmp_path / "data"
    # Tiny clean + curated layers matching contract columns.
    _write_pq(
        out / "clean" / "auth" / "day=1" / "data_0.parquet",
        "SELECT 10::BIGINT AS time, 'U1@DOM1' AS src_user, 'U1@DOM1' AS dst_user, 'C1' AS src_comp, "
        "'C2' AS dst_comp, 'Kerberos' AS auth_type, 'Network' AS logon_type, 'LogOn' AS auth_orient, "
        "'Success' AS outcome, 1::BIGINT AS day",
    )
    _write_pq(
        out / "curated" / "flow_coverage.parquet",
        "SELECT 1::BIGINT AS day, 1::BIGINT AS flow_rows, 1.0::DOUBLE AS ratio_to_full_day, 'full' AS flow_coverage",
    )
    _write_pq(
        out / "curated" / "edge_day" / "day=1" / "data_0.parquet",
        "SELECT 1::BIGINT AS day, 'U1@DOM1' AS src_user, 'C1' AS src_comp, 'C2' AS dst_comp, "
        "false AS is_local, 1::BIGINT AS n_logon, 0::BIGINT AS n_ntlm, 10::BIGINT AS first_time, 10::BIGINT AS last_time",
    )
    _write_pq(
        out / "curated" / "host_day" / "day=1" / "data_0.parquet",
        "SELECT 1::BIGINT AS day, 'C1' AS host, 1::BIGINT AS n_logon_out, 1::BIGINT AS n_dst_hosts, "
        "1::BIGINT AS n_users_out, 0::BIGINT AS n_logon_in, 0::BIGINT AS n_src_hosts_in, "
        "0::BIGINT AS n_users_in, 1::BIGINT AS n_flows_out, 1::BIGINT AS fanout_smb_rpc, 'full' AS flow_coverage",
    )
    _write_pq(
        out / "curated" / "edge.parquet",
        "SELECT 'U1@DOM1' AS src_user, 'C1' AS src_comp, 'C2' AS dst_comp, false AS is_local, "
        "10::BIGINT AS first_time, 1::BIGINT AS first_day, 1::BIGINT AS last_day, 1::BIGINT AS n_days, "
        "1::BIGINT AS n_logon, 0::BIGINT AS n_ntlm",
    )
    _write_pq(
        out / "curated" / "dim_user.parquet",
        "SELECT 'U1@DOM1' AS src_user, 'DOM1' AS domain, 1::BIGINT AS first_day, 1::BIGINT AS last_day, "
        "1::BIGINT AS n_active_days, 1::BIGINT AS n_logon, 1::BIGINT AS n_logon_remote, "
        "1::BIGINT AS n_src_hosts, 1::BIGINT AS n_dst_hosts, 0::BIGINT AS n_ntlm",
    )
    _write_pq(
        out / "curated" / "dim_host.parquet",
        "SELECT 'C1' AS host, 1::BIGINT AS first_day, 1::BIGINT AS last_day, 1::BIGINT AS n_active_days, "
        "0::BIGINT AS n_logon_in, 0::BIGINT AS n_users_in, 0::BIGINT AS n_src_hosts_in, "
        "1::BIGINT AS n_logon_out, 1::BIGINT AS n_users_out, 1::BIGINT AS n_dst_hosts, "
        "0::BIGINT AS n_logon_local, true AS in_auth, true AS in_flows, 'workstation' AS role",
    )

    clean_m = layer_manifest.write_manifest(out, "clean")
    cur_m = layer_manifest.write_manifest(out, "curated")
    cc_path = tmp_path / "clean_checks.json"
    kc_path = tmp_path / "curated_checks.json"
    cc_path.write_text(json.dumps({
        "layer": "clean",
        "days": [1],
        "manifest_fingerprint": clean_m["fingerprint"],
        "checks": [{"id": f"C{i:02d}", "status": "PASS"} for i in range(1, 32)],
    }), encoding="utf-8")
    kc_path.write_text(json.dumps({
        "layer": "curated",
        "days": [1],
        "manifest_fingerprint": cur_m["fingerprint"],
        "checks": [{"id": f"K{i:02d}", "status": "PASS"} for i in range(1, 28)],
    }), encoding="utf-8")

    lin = bl.build_lineage(out, clean_checks_path=cc_path, curated_checks_path=kc_path)
    by_id = {n["id"]: n for n in lin["nodes"]}
    assert by_id["clean.auth"]["status"] == "VERIFIED"
    assert by_id["curated.edge"]["status"] == "VERIFIED"
    assert by_id["V2"]["status"] == "VERIFIED"
    assert by_id["tv4.alerts"]["status"] == "UNKNOWN"
    assert by_id["tv6.logon_proc"]["status"] == "UNKNOWN"
    assert by_id["V5"]["status"] == "UNKNOWN"
    assert str(tmp_path) not in json.dumps(lin)
    assert "/home/" not in json.dumps(lin)

    # Simulate stale upstream clean manifest fingerprint recorded in curated/_manifest.json.
    cur_data = json.loads((out / "curated" / "_manifest.json").read_text(encoding="utf-8"))
    cur_data["upstream"]["clean_manifest_fingerprint"] = "0" * 64
    (out / "curated" / "_manifest.json").write_text(json.dumps(cur_data), encoding="utf-8")
    lin_stale = bl.build_lineage(out, clean_checks_path=cc_path, curated_checks_path=kc_path)
    by_id_stale = {n["id"]: n for n in lin_stale["nodes"]}
    assert by_id_stale["curated.edge"]["status"] == "STALE"
    assert by_id_stale["V2"]["status"] == "STALE"


class LineageTests(unittest.TestCase):
    """The checks above, run by the team's runner (python -m unittest discover -s tests); pytest runs them
    too. Each gets its own temporary folder, as pytest's tmp_path gave."""

    def test_lineage_spec_integrity(self):
        _test_lineage_spec_integrity()

    def test_lineage_edges_match_real_consumer_code(self):
        _test_lineage_edges_match_real_consumer_code()

    def test_build_lineage_statuses_and_stale_upstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            _test_build_lineage_statuses_and_stale_upstream(Path(tmp))


if __name__ == "__main__":
    unittest.main()
