-- analysis/sql/02_user_hour_features.sql
-- Pure ANSI SQL (DuckDB and Spark SQL compatible) for TV4 features_user_hour (b2).
-- Reads from pre-aggregated table/view hourly_edges (01_hourly_edges.sql) and v_auth_human_remote (for Fail counts).
-- Strictly causal: host rarity prev_users_on_dst uses ONLY days < day (zero future leakage).

WITH first_user_dst AS (
    SELECT
        user_id,
        dst_comp,
        MIN(hour_bin) AS first_hb,
        MIN(day) AS first_day
    FROM hourly_edges
    GROUP BY user_id, dst_comp
),
first_src_dst AS (
    SELECT
        src_comp,
        dst_comp,
        MIN(hour_bin) AS first_hb
    FROM hourly_edges
    GROUP BY src_comp, dst_comp
),
first_user_src AS (
    SELECT
        user_id,
        src_comp,
        MIN(hour_bin) AS first_hb
    FROM hourly_edges
    GROUP BY user_id, src_comp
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
        ) AS prev_users_on_dst
    FROM host_daily_counts
),
-- Distinct users seen on a source so far today, up to and including the
-- current hour. A whole-day count would let an hour see later logons.
src_user_first AS (
    SELECT src_comp, day, user_id, MIN(hour_of_day) AS h0
    FROM hourly_edges
    WHERE day BETWEEN {DAY_LO} AND {DAY_HI}
    GROUP BY src_comp, day, user_id
),
src_new_by_hour AS (
    SELECT src_comp, day, h0 AS hour_of_day, COUNT(*) AS n_new
    FROM src_user_first
    GROUP BY src_comp, day, h0
),
src_hours AS (
    SELECT DISTINCT src_comp, day, hour_of_day
    FROM hourly_edges
    WHERE day BETWEEN {DAY_LO} AND {DAY_HI}
),
src_daily_users AS (
    SELECT
        sh.src_comp,
        sh.day,
        sh.hour_of_day,
        SUM(COALESCE(n.n_new, 0)) OVER (
            PARTITION BY sh.src_comp, sh.day
            ORDER BY sh.hour_of_day
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS src_distinct_users_day
    FROM src_hours sh
    LEFT JOIN src_new_by_hour n
        ON sh.src_comp = n.src_comp AND sh.day = n.day AND sh.hour_of_day = n.hour_of_day
),
fail_user_hour AS (
    SELECT
        user_id,
        day,
        hour_of_day,
        CAST(COUNT(*) AS INTEGER) AS n_logon_fail
    FROM v_auth_fail_remote
    WHERE day BETWEEN {DAY_LO} AND {DAY_HI}
    GROUP BY user_id, day, hour_of_day
),
enriched AS (
    SELECT
        e.user_id,
        e.day,
        e.hour_of_day,
        e.hour_bin,
        e.src_comp,
        e.dst_comp,
        e.n_events,
        e.n_ntlm,
        e.n_network,
        CASE WHEN e.hour_bin = fud.first_hb THEN 1 ELSE 0 END AS is_new_user_dst,
        CASE WHEN e.hour_bin = fsd.first_hb THEN 1 ELSE 0 END AS is_new_src_dst,
        CASE WHEN e.hour_bin = fus.first_hb THEN 1 ELSE 0 END AS is_new_user_src,
        1.0 / (1.0 + COALESCE(hp.prev_users_on_dst, 0)) AS dst_rarity,
        COALESCE(sdu.src_distinct_users_day, 1) AS src_distinct_users_day
    FROM hourly_edges e
    LEFT JOIN first_user_dst fud  ON e.user_id = fud.user_id AND e.dst_comp = fud.dst_comp
    LEFT JOIN first_src_dst fsd   ON e.src_comp = fsd.src_comp AND e.dst_comp = fsd.dst_comp
    LEFT JOIN first_user_src fus  ON e.user_id = fus.user_id AND e.src_comp = fus.src_comp
    LEFT JOIN host_hist_pop hp    ON e.dst_comp = hp.dst_comp AND e.day = hp.day
    LEFT JOIN src_daily_users sdu ON e.src_comp = sdu.src_comp AND e.day = sdu.day
                                  AND e.hour_of_day = sdu.hour_of_day
    WHERE e.day BETWEEN {DAY_LO} AND {DAY_HI}
),
-- Distinct (user_id, hour_bin, dst_comp) so sum_new_dst_rarity counts each new target host once per hour
user_dst_hour AS (
    SELECT
        user_id,
        hour_bin,
        dst_comp,
        MAX(is_new_user_dst) AS is_new_user_dst,
        MAX(dst_rarity) AS dst_rarity,
        SUM(n_events) AS n_ev
    FROM enriched
    GROUP BY user_id, hour_bin, dst_comp
),
user_new_rarity AS (
    SELECT
        user_id,
        hour_bin,
        CAST(SUM(CASE WHEN is_new_user_dst = 1 THEN dst_rarity ELSE 0.0 END) AS DOUBLE) AS sum_new_dst_rarity
    FROM user_dst_hour
    GROUP BY user_id, hour_bin
),
src_ranked AS (
    SELECT
        user_id,
        hour_bin,
        src_comp,
        ROW_NUMBER() OVER (
            PARTITION BY user_id, hour_bin
            ORDER BY SUM(is_new_user_dst) DESC, SUM(n_events) DESC, src_comp ASC
        ) AS rn
    FROM enriched
    GROUP BY user_id, hour_bin, src_comp
),
dst_ranked AS (
    SELECT
        user_id,
        hour_bin,
        dst_comp,
        ROW_NUMBER() OVER (
            PARTITION BY user_id, hour_bin
            ORDER BY is_new_user_dst DESC, dst_rarity DESC, n_ev DESC, dst_comp ASC
        ) AS rn
    FROM user_dst_hour
)
SELECT
    e.user_id,
    e.day,
    e.hour_of_day,
    e.hour_bin,
    CAST(SUM(e.n_events) AS INTEGER) AS n_logon_success,
    CAST(COUNT(DISTINCT e.dst_comp) AS INTEGER) AS n_dst_hosts,
    CAST(COUNT(DISTINCT CASE WHEN e.is_new_user_dst = 1 THEN e.dst_comp END) AS INTEGER) AS n_new_user_dst,
    CAST(COUNT(DISTINCT CASE WHEN e.is_new_src_dst = 1 THEN CONCAT(e.src_comp, '->', e.dst_comp) END) AS INTEGER) AS n_new_src_dst,
    CAST(COUNT(DISTINCT CASE WHEN e.is_new_user_src = 1 THEN e.src_comp END) AS INTEGER) AS n_new_user_src,
    CAST(MAX(e.dst_rarity) AS DOUBLE) AS max_dst_rarity,
    CAST(COALESCE(MAX(unr.sum_new_dst_rarity), 0.0) AS DOUBLE) AS sum_new_dst_rarity,
    CAST(COALESCE(MAX(f.n_logon_fail), 0) AS INTEGER) AS n_logon_fail,
    CAST(COALESCE(MAX(f.n_logon_fail), 0) AS DOUBLE)
        / (SUM(e.n_events) + COALESCE(MAX(f.n_logon_fail), 0)) AS fail_ratio,
    CAST(SUM(e.n_network) AS DOUBLE) / SUM(e.n_events) AS network_logon_ratio,
    CAST(SUM(e.n_ntlm) AS DOUBLE) / SUM(e.n_events) AS ntlm_ratio,
    CAST(COUNT(DISTINCT CASE WHEN e.is_new_user_dst = 1 AND e.n_ntlm > 0 THEN e.dst_comp END) AS INTEGER) AS n_ntlm_new_edges,
    CAST(CASE WHEN e.hour_of_day < 8 OR e.hour_of_day >= 18 THEN 1 ELSE 0 END AS TINYINT) AS is_off_hours,
    CAST(MAX(e.src_distinct_users_day) AS INTEGER) AS max_src_distinct_users,
    MAX(sr.src_comp) AS primary_src_comp,
    MAX(dr.dst_comp) AS top_dst_comp
FROM enriched e
LEFT JOIN user_new_rarity unr
    ON e.user_id = unr.user_id AND e.hour_bin = unr.hour_bin
LEFT JOIN fail_user_hour f
    ON e.user_id = f.user_id AND e.day = f.day AND e.hour_of_day = f.hour_of_day
LEFT JOIN src_ranked sr
    ON e.user_id = sr.user_id AND e.hour_bin = sr.hour_bin AND sr.rn = 1
LEFT JOIN dst_ranked dr
    ON e.user_id = dr.user_id AND e.hour_bin = dr.hour_bin AND dr.rn = 1
GROUP BY e.user_id, e.day, e.hour_of_day, e.hour_bin
ORDER BY e.day, e.hour_of_day, e.user_id;
