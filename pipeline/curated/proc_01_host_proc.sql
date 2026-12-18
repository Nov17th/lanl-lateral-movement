-- host_proc: one row per (host, process), when it first and last started there.
-- Input view: proc_clean.
--
-- host_first_day = first day the host has any Start. On a host's first days almost every process is "first seen"
-- (warm-up), and on some days a process becomes new on thousands of hosts at once (software rollout);
-- pipeline/curated/logon_proc_01_proc_new_flags.sql handles both.

WITH pairs AS (
    SELECT
        comp,
        proc,
        min(time)            AS first_time,
        max(time)            AS last_time,
        min(day)             AS first_day,
        max(day)             AS last_day,
        count(*)             AS n_starts,
        count(DISTINCT day)  AS n_days,
        count(DISTINCT "user") AS n_users
    FROM proc_clean
    GROUP BY comp, proc
)
SELECT
    comp,
    proc,
    first_time,
    last_time,
    first_day,
    last_day,
    n_starts,
    n_days,
    n_users,
    min(first_day) OVER (PARTITION BY comp) AS host_first_day
FROM pairs
