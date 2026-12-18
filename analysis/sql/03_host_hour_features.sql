-- analysis/sql/03_host_hour_features.sql
-- Pure ANSI SQL (DuckDB and Spark SQL compatible) for TV4 features_host_hour (Q3, b2).
-- Reads from pre-aggregated table/view hourly_edges (01_hourly_edges.sql).
-- Strictly causal: prev_users_on_host uses ONLY days < day (zero future leakage).

WITH first_user_dst AS (
    SELECT
        user_id,
        dst_comp,
        MIN(hour_bin) AS first_hb,
        MIN(day) AS first_day
    FROM hourly_edges
    GROUP BY user_id, dst_comp
),
host_active_days AS (
    SELECT DISTINCT dst_comp, day
    FROM hourly_edges
),
host_new_users_by_day AS (
    SELECT
        dst_comp,
        first_day AS day,
        COUNT(*) AS new_users_that_day
    FROM first_user_dst
    GROUP BY dst_comp, first_day
),
host_daily_counts AS (
    SELECT
        a.dst_comp,
        a.day,
        COALESCE(n.new_users_that_day, 0) AS new_users_that_day
    FROM host_active_days a
    LEFT JOIN host_new_users_by_day n
        ON a.dst_comp = n.dst_comp AND a.day = n.day
),
host_hist_pop AS (
    SELECT
        dst_comp,
        day,
        COALESCE(
            SUM(new_users_that_day) OVER (
                PARTITION BY dst_comp
                ORDER BY day
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
            ),
            0
        ) AS prev_users_on_host
    FROM host_daily_counts
),
enriched AS (
    SELECT
        e.dst_comp,
        e.day,
        e.hour_of_day,
        e.hour_bin,
        e.user_id,
        e.src_comp,
        e.n_events,
        e.n_ntlm,
        CASE WHEN e.hour_bin = fud.first_hb THEN 1 ELSE 0 END AS is_new_user_to_host,
        COALESCE(hp.prev_users_on_host, 0) AS prev_users_on_host
    FROM hourly_edges e
    LEFT JOIN first_user_dst fud ON e.user_id = fud.user_id AND e.dst_comp = fud.dst_comp
    LEFT JOIN host_hist_pop hp   ON e.dst_comp = hp.dst_comp AND e.day = hp.day
    WHERE e.day BETWEEN {DAY_LO} AND {DAY_HI}
)
SELECT
    dst_comp,
    day,
    hour_of_day,
    hour_bin,
    CAST(COUNT(DISTINCT CASE WHEN is_new_user_to_host = 1 THEN user_id END) AS INTEGER) AS n_new_users_to_host,
    CAST(COUNT(DISTINCT CASE WHEN is_new_user_to_host = 1 THEN user_id END) AS DOUBLE)
        / COUNT(DISTINCT user_id) AS new_user_ratio,
    CAST(COUNT(DISTINCT user_id) AS INTEGER) AS n_distinct_users_to_host,
    CAST(COUNT(DISTINCT src_comp) AS INTEGER) AS n_distinct_src_comps,
    CAST(MAX(prev_users_on_host) AS INTEGER) AS prev_users_on_host,
    CAST(SUM(n_ntlm) AS DOUBLE) / SUM(n_events) AS host_ntlm_ratio,
    MIN(CASE WHEN is_new_user_to_host = 1 THEN user_id END) AS sample_new_user
FROM enriched
GROUP BY dst_comp, day, hour_of_day, hour_bin
ORDER BY day, hour_of_day, dst_comp;
