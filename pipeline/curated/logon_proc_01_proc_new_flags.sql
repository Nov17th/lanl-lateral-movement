-- Step 1: proc_new_flags, one row per (host, process): when it was new there and how widespread it was then.
-- Input view: host_proc. Causal: uses only what was known at first_time.
--
-- host_age_days    days between the host's first proc day and this process's first day on it. On young hosts
--                  almost every process is new (100% / 19% / 11% at host age 0 / 1 / 2 days), so step 2 counts a
--                  new process as "mature" only from host age warmup_days on.
-- n_hosts_new_24h  hosts on which this process was first seen in the 24 h up to first_time (this one included).
--                  Large values = software rollout. The attacker's tools also spread (10-99 hosts in 24 h), so
--                  step 2 keeps several cut-offs instead of one.

SELECT
    comp,
    proc,
    first_time,
    first_day,
    host_first_day,
    first_day - host_first_day AS host_age_days,
    count(*) OVER (PARTITION BY proc ORDER BY first_time
                   RANGE BETWEEN 86399 PRECEDING AND CURRENT ROW) AS n_hosts_new_24h
FROM host_proc
