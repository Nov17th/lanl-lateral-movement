-- analysis/sql/01_hourly_edges.sql
-- Pure ANSI SQL (DuckDB and Spark SQL compatible).
-- Pre-aggregates cleaned remote human LogOn Success events by (user_id, src_comp, dst_comp, day, hour_of_day, hour_bin).

SELECT
    user_id,
    src_comp,
    dst_comp,
    day,
    hour_of_day,
    hour_bin,
    CAST(COUNT(*) AS INTEGER) AS n_events,
    CAST(SUM(CASE WHEN auth_type_clean = 'NTLM' THEN 1 ELSE 0 END) AS INTEGER) AS n_ntlm,
    CAST(SUM(CASE WHEN logon_type_clean = 'Network' THEN 1 ELSE 0 END) AS INTEGER) AS n_network
FROM v_auth_success_remote
WHERE day BETWEEN {DAY_LO} AND {DAY_HI}
GROUP BY user_id, src_comp, dst_comp, day, hour_of_day, hour_bin;
