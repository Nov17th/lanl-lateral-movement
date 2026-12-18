-- Step 4 (per day): process Starts in [t, t + window_s] that run under the account that logged on.
-- Input views: pts_su (comp, "user", time), proc_win_user (comp, "user", time; user accounts only), logon_params.
-- Same running-total method as step 3, per (host, account). A feature only: 9.8% of red team logons vs 0.1% of
-- normal ones have it, too few to filter processes by account.

WITH ev AS (
    SELECT comp, "user", time, 1 AS ord, 1 AS w FROM proc_win_user
    UNION ALL
    SELECT comp, "user", time, 0, 0 FROM pts_su
    UNION ALL
    SELECT p.comp, p."user", p.time + prm.window_s, 2, 0 FROM pts_su p CROSS JOIN logon_params prm
),
cum AS (
    SELECT comp, "user", time, ord,
           sum(w) OVER (PARTITION BY comp, "user" ORDER BY time, ord
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS c
    FROM ev
)
SELECT s.comp, s."user", s.time, CAST(e.c - s.c AS BIGINT) AS n_same_user
FROM cum s
CROSS JOIN logon_params prm
JOIN cum e ON e.comp = s.comp AND e."user" = s."user" AND e.ord = 2 AND e.time = s.time + prm.window_s
WHERE s.ord = 0
