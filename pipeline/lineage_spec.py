"""Declared lineage graph for the LANL lateral movement pipeline.

Plain Python metadata (stdlib only) describing nodes across five layers
(raw -> clean -> curated -> analysis -> views), their owners (TV1-TV6),
and directed edges backed by a real source-file reference verified by
tests/test_lineage.py so the spec cannot silently go stale.
"""

from __future__ import annotations

from dataclasses import dataclass

LAYERS: tuple[str, ...] = ("raw", "clean", "curated", "analysis", "views")


@dataclass(frozen=True)
class LineageNode:
    id: str
    label: str
    layer: str
    owner: str
    rel_path: str
    builder: str
    tv6_manifest: str | None = None
    tv6_checks: str | None = None


@dataclass(frozen=True)
class LineageEdge:
    src: str
    dst: str
    consumer_file: str
    expected_token: str


NODES: tuple[LineageNode, ...] = (
    # Raw layer (TV1)
    LineageNode("raw.auth", "raw.auth", "raw", "TV1", "auth/day=N", "checks/lanl_check.py"),
    LineageNode("raw.flows", "raw.flows", "raw", "TV1", "flows/day=N", "checks/lanl_check.py"),
    LineageNode("raw.dns", "raw.dns", "raw", "TV1", "dns/day=N", "checks/lanl_check.py"),
    LineageNode("raw.proc", "raw.proc", "raw", "TV1", "proc/day=N", "checks/lanl_check.py"),
    LineageNode("raw.redteam", "raw.redteam", "raw", "TV1", "redteam/day=N", "checks/lanl_check.py"),
    # Clean layer (TV3, TV6)
    LineageNode("clean.auth", "clean.auth", "clean", "TV3", "clean/auth/day=N", "pipeline/run_clean_auth.py"),
    LineageNode(
        "clean.proc",
        "clean.proc",
        "clean",
        "TV6",
        "clean/proc/day=N",
        "pipeline/run_clean_proc.py",
        tv6_manifest="reports/tv6/clean_proc/manifest.json",
        tv6_checks="reports/tv6/clean_proc/checks.json",
    ),
    # Curated layer (TV3)
    LineageNode("curated.flow_coverage", "flow_coverage", "curated", "TV3",
                "curated/flow_coverage.parquet", "pipeline/run_curated.py"),
    LineageNode("curated.edge_day", "edge_day", "curated", "TV3",
                "curated/edge_day/day=N", "pipeline/run_curated.py"),
    LineageNode("curated.host_day", "host_day", "curated", "TV3",
                "curated/host_day/day=N", "pipeline/run_curated.py"),
    LineageNode("curated.edge", "edge", "curated", "TV3",
                "curated/edge.parquet", "pipeline/run_curated.py"),
    LineageNode("curated.dim_user", "dim_user", "curated", "TV3",
                "curated/dim_user.parquet", "pipeline/run_curated.py"),
    LineageNode("curated.dim_host", "dim_host", "curated", "TV3",
                "curated/dim_host.parquet", "pipeline/run_curated.py"),
    # Analysis layer (TV1, TV2, TV3, TV4, TV6)
    LineageNode("tv2.rhythm", "TV2 rhythm", "analysis", "TV2",
                "curated/tv2/network_hourly.parquet", "analysis/network_rhythm.py"),
    LineageNode("tv2.scaling", "TV2 scaling", "analysis", "TV2",
                "curated/tv2/scaling_results.parquet", "analysis/run_scaling.py"),
    LineageNode("tv1.spread", "TV1 spread", "analysis", "TV1",
                "analysis/spread/remote_logon.parquet", "analysis/spread.py"),
    LineageNode("tv3.quality", "TV3 quality CSVs", "analysis", "TV3",
                "reports/quality", "pipeline/run_quality.py"),
    LineageNode("tv4.alerts", "TV4 alerts", "analysis", "TV4",
                "tv4/alerts_user_day.parquet", "analysis/score_anomalies.py"),
    LineageNode(
        "tv6.logon_proc",
        "TV6 logon_proc",
        "analysis",
        "TV6",
        "curated/tv6/logon_proc",
        "pipeline/run_logon_proc.py",
        tv6_manifest="reports/tv6/logon_proc/manifest.json",
        tv6_checks="reports/tv6/logon_proc/checks.json",
    ),
    LineageNode(
        "tv6.machine_groups",
        "TV6 host groups",
        "analysis",
        "TV6",
        "curated/tv6/b4_rolling/host_group_by_day.parquet",
        "analysis/machine_groups_rolling.py",
        tv6_manifest="reports/tv6/machine_groups_rolling/manifest.json",
        tv6_checks="reports/tv6/machine_groups_rolling/checks.json",
    ),
    LineageNode(
        "tv6.isolation_forest",
        "TV6 IsoForest",
        "analysis",
        "TV6",
        "curated/tv6/b6/eval_if_curves.parquet",
        "analysis/evaluate_ml.py",
        tv6_manifest="reports/tv6/evaluate_ml/manifest.json",
        tv6_checks="reports/tv6/evaluate_ml/checks.json",
    ),
    # Dashboard views (V1-V9)
    LineageNode("V1", "V1 · Network rhythm", "views", "TV2",
                "dashboard/views/network_rhythm.py", "dashboard/views/network_rhythm.py"),
    LineageNode("V2", "V2 · Activity heatmap", "views", "TV5",
                "dashboard/views/activity_heatmap.py", "dashboard/views/activity_heatmap.py"),
    LineageNode("V3", "V3 · Alert queue", "views", "TV4",
                "dashboard/views/alert_queue.py", "dashboard/views/alert_queue.py"),
    LineageNode("V4", "V4 · Entity profile", "views", "TV5",
                "dashboard/views/entity_profile.py", "dashboard/views/entity_profile.py"),
    LineageNode("V5", "V5 · Spread graph", "views", "TV1",
                "dashboard/views/spread_graph.py", "dashboard/views/spread_graph.py"),
    LineageNode("V6", "V6 · Host clusters", "views", "TV6",
                "dashboard/views/host_groups.py", "dashboard/views/host_groups.py"),
    LineageNode("V7", "V7 · Thresholds", "views", "TV4",
                "dashboard/views/threshold_selection.py", "dashboard/views/threshold_selection.py"),
    LineageNode("V8", "V8 · Data quality", "views", "TV3",
                "dashboard/views/data_quality.py", "dashboard/views/data_quality.py"),
    LineageNode("V9", "V9 · Scaling", "views", "TV2",
                "dashboard/views/scaling.py", "dashboard/views/scaling.py"),
)

EDGES: tuple[LineageEdge, ...] = (
    # raw -> clean
    LineageEdge("raw.auth", "clean.auth", "pipeline/run_clean_auth.py", "auth"),
    LineageEdge("raw.proc", "clean.proc", "pipeline/run_clean_proc.py", "proc"),
    # raw/clean -> curated
    LineageEdge("raw.flows", "curated.flow_coverage", "pipeline/run_curated.py", "flows"),
    LineageEdge("clean.auth", "curated.edge_day", "pipeline/run_curated.py", "clean"),
    LineageEdge("curated.edge_day", "curated.host_day", "pipeline/curated/02_host_day.sql", "edge_day"),
    LineageEdge("raw.flows", "curated.host_day", "pipeline/run_curated.py", "flows"),
    LineageEdge("curated.flow_coverage", "curated.host_day", "pipeline/curated/02_host_day.sql", "flow_coverage"),
    LineageEdge("curated.edge_day", "curated.edge", "pipeline/curated/03_edge.sql", "edge_day_all"),
    LineageEdge("curated.edge_day", "curated.dim_user", "pipeline/curated/04_dim_user.sql", "edge_day_all"),
    LineageEdge("curated.edge_day", "curated.dim_host", "pipeline/curated/05_dim_host.sql", "edge_day_all"),
    LineageEdge("curated.host_day", "curated.dim_host", "pipeline/curated/05_dim_host.sql", "host_day_all"),
    # -> analysis
    LineageEdge("clean.auth", "tv2.rhythm", "analysis/tv2_common.py", "clean"),
    LineageEdge("raw.flows", "tv2.rhythm", "analysis/tv2_common.py", "flows"),
    LineageEdge("clean.auth", "tv2.scaling", "analysis/tv2_common.py", "clean"),
    LineageEdge("raw.flows", "tv2.scaling", "analysis/tv2_common.py", "flows"),
    LineageEdge("clean.auth", "tv1.spread", "analysis/spread.py", "clean/auth"),
    LineageEdge("raw.redteam", "tv1.spread", "analysis/spread.py", "redteam"),
    LineageEdge("raw.auth", "tv3.quality", "pipeline/run_quality.py", "auth"),
    LineageEdge("raw.flows", "tv3.quality", "pipeline/run_quality.py", "flows"),
    LineageEdge("raw.dns", "tv3.quality", "pipeline/run_quality.py", "dns"),
    LineageEdge("raw.proc", "tv3.quality", "pipeline/run_quality.py", "proc"),
    LineageEdge("raw.redteam", "tv3.quality", "pipeline/run_quality.py", "redteam"),
    LineageEdge("clean.auth", "tv3.quality", "pipeline/run_quality.py", "clean/auth"),
    LineageEdge("raw.auth", "tv4.alerts", "analysis/run_features.py", "auth"),
    LineageEdge("clean.auth", "tv4.alerts", "analysis/run_features.py", "clean/auth"),
    LineageEdge("curated.edge_day", "tv4.alerts", "analysis/run_features.py", "curated/edge_day"),
    LineageEdge("curated.host_day", "tv4.alerts", "analysis/score_anomalies.py", "host_day"),
    LineageEdge("curated.dim_host", "tv4.alerts", "analysis/score_anomalies.py", "dim_host.parquet"),
    LineageEdge("raw.redteam", "tv4.alerts", "analysis/score_anomalies.py", "redteam"),
    LineageEdge("clean.auth", "tv6.logon_proc", "pipeline/run_logon_proc.py", "clean/auth"),
    LineageEdge("clean.proc", "tv6.logon_proc", "pipeline/run_logon_proc.py", "clean/proc"),
    LineageEdge("raw.redteam", "tv6.logon_proc", "pipeline/run_logon_proc.py", "redteam"),
    LineageEdge("curated.edge_day", "tv6.machine_groups", "analysis/machine_groups_rolling.py", "curated/edge_day"),
    LineageEdge("curated.dim_host", "tv6.machine_groups", "analysis/machine_groups_rolling.py", "dim_host.parquet"),
    LineageEdge("raw.redteam", "tv6.machine_groups", "analysis/machine_groups_rolling.py", "redteam"),
    LineageEdge("tv4.alerts", "tv6.isolation_forest", "analysis/evaluate_ml.py", "alerts_user_day.parquet"),
    LineageEdge("tv6.logon_proc", "tv6.isolation_forest", "analysis/isolation_forest.py", "logon_proc"),
    LineageEdge("raw.redteam", "tv6.isolation_forest", "analysis/evaluate_ml.py", "redteam"),
    # -> views
    LineageEdge("tv2.rhythm", "V1", "dashboard/views/network_rhythm.py", "network_hourly.parquet"),
    LineageEdge("clean.auth", "V2", "dashboard/views/activity_heatmap.py", "clean/auth"),
    LineageEdge("curated.edge", "V2", "dashboard/lanl_data.py", "edge.parquet"),
    LineageEdge("tv4.alerts", "V3", "dashboard/views/alert_queue.py", "alerts_user_day"),
    LineageEdge("clean.auth", "V4", "dashboard/views/entity_profile.py", "clean/auth"),
    LineageEdge("curated.edge", "V4", "dashboard/lanl_data.py", "edge.parquet"),
    LineageEdge("clean.proc", "V4", "dashboard/process_data.py", "clean/proc"),
    LineageEdge("tv6.logon_proc", "V4", "dashboard/process_data.py", "logon_proc"),
    LineageEdge("tv1.spread", "V5", "dashboard/spread_data.py", "remote_logon.parquet"),
    LineageEdge("curated.edge", "V5", "dashboard/views/spread_graph.py", "edge.parquet"),
    LineageEdge("tv4.alerts", "V5", "dashboard/soc_replay.py", "alerts_user_day"),
    LineageEdge("raw.redteam", "V5", "dashboard/spread_data.py", "redteam"),
    LineageEdge("tv6.machine_groups", "V6", "dashboard/group_data.py", "host_group_by_day.parquet"),
    LineageEdge("tv6.logon_proc", "V6", "dashboard/group_data.py", "logon_proc"),
    LineageEdge("tv1.spread", "V6", "dashboard/group_data.py", "remote_logon.parquet"),
    LineageEdge("tv4.alerts", "V7", "dashboard/views/threshold_selection.py", "eval_q6_curves"),
    LineageEdge("tv6.isolation_forest", "V7", "dashboard/ml_overlay.py", "eval_if_curves"),
    LineageEdge("tv3.quality", "V8", "dashboard/views/data_quality.py", "reports/quality"),
    LineageEdge("curated.flow_coverage", "V8", "dashboard/quality_data.py", "curated/flow_coverage"),
    LineageEdge("clean.auth", "V8", "dashboard/quality_data.py", "lineage"),
    LineageEdge("curated.edge", "V8", "dashboard/quality_data.py", "lineage"),
    LineageEdge("tv2.scaling", "V9", "dashboard/views/scaling.py", "scaling_results.parquet"),
)

NODE_BY_ID: dict[str, LineageNode] = {n.id: n for n in NODES}
