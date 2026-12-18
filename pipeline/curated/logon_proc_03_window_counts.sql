-- Step 3 (per day): process Starts on a host in [t, t + window_s] for every logon time t.
-- Input views: pts (comp, time)   distinct (destination host, logon second) of one day
--              proc_win            Starts that can fall in those windows (may cross midnight), with step 2's flags
--              logon_params (window_s)
--
-- Why not a plain range join: a few servers get ~8M logons each, so pairing every logon with every process in its
-- window would create billions of rows. Instead, per host, sort logon points and process starts on one time line
-- and keep running totals:
--   total at the window start (taken before Starts at the same second)  = Starts before t
--   total at the window end   (taken after Starts at the same second)   = Starts up to t + window_s
--   difference = Starts in [t, t + window_s], both ends inclusive, as in checks/lanl_proc_check.py.
-- pipeline/run_logon_proc.py checks this against a direct range join on a sample (check K4).

WITH ev AS (
    SELECT comp, time, 1 AS ord, 1 AS w_all, is_new AS w_new, is_new_mature AS w_mat,
           is_new_lt10 AS w_10, is_new_lt50 AS w_50, is_new_lt100 AS w_100, is_new_lt500 AS w_500
    FROM proc_win
    UNION ALL
    SELECT comp, time, 0, 0, 0, 0, 0, 0, 0, 0 FROM pts
    UNION ALL
    SELECT p.comp, p.time + prm.window_s, 2, 0, 0, 0, 0, 0, 0, 0 FROM pts p CROSS JOIN logon_params prm
),
cum AS (
    SELECT comp, time, ord,
           sum(w_all) OVER w AS c_all, sum(w_new) OVER w AS c_new, sum(w_mat) OVER w AS c_mat,
           sum(w_10) OVER w AS c_10, sum(w_50) OVER w AS c_50, sum(w_100) OVER w AS c_100,
           sum(w_500) OVER w AS c_500
    FROM ev
    WINDOW w AS (PARTITION BY comp ORDER BY time, ord ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
)
SELECT
    s.comp,
    s.time,
    CAST(e.c_all - s.c_all AS BIGINT) AS n_proc,
    CAST(e.c_new - s.c_new AS BIGINT) AS n_new,
    CAST(e.c_mat - s.c_mat AS BIGINT) AS n_new_mature,
    CAST(e.c_10  - s.c_10  AS BIGINT) AS n_new_lt10,
    CAST(e.c_50  - s.c_50  AS BIGINT) AS n_new_lt50,
    CAST(e.c_100 - s.c_100 AS BIGINT) AS n_new_lt100,
    CAST(e.c_500 - s.c_500 AS BIGINT) AS n_new_lt500
FROM cum s
CROSS JOIN logon_params prm
JOIN cum e ON e.comp = s.comp AND e.ord = 2 AND e.time = s.time + prm.window_s
WHERE s.ord = 0
