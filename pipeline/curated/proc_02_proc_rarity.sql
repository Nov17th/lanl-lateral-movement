-- proc_rarity: one row per process, on how many hosts it ever starts and how often.
-- Input view: proc_clean.
-- Process names are anonymised (P + number), so a process can only be judged by how rare it is.

SELECT
    proc,
    count(DISTINCT comp)  AS n_hosts,
    count(*)              AS n_starts,
    count(DISTINCT day)   AS n_days,
    count(DISTINCT "user") AS n_users,
    min(time)             AS first_time,
    min(day)              AS first_day
FROM proc_clean
GROUP BY proc
