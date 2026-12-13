-- Step 2: proc_events, one row per process Start with its "new" flags (a view, not stored).
-- Input views: proc_clean, proc_new_flags (step 1), logon_params (window_s, warmup_days).
--
-- is_new          first Start ever of this process on this host (as in checks/lanl_proc_check.py, docs/glossary.md)
-- is_new_mature   is_new and the host has >= warmup_days of proc history
-- is_new_ltK      is_new_mature and fewer than K hosts first ran the process in the last 24 h
--                 (K = 10, 50, 100, 500: a sensitivity range, not one chosen cut-off)

SELECT
    p.comp,
    p.time,
    p."user",
    p.acct_kind,
    p.day,
    CASE WHEN p.time = f.first_time THEN 1 ELSE 0 END AS is_new,
    CASE WHEN p.time = f.first_time AND f.host_age_days >= prm.warmup_days THEN 1 ELSE 0 END AS is_new_mature,
    CASE WHEN p.time = f.first_time AND f.host_age_days >= prm.warmup_days
              AND f.n_hosts_new_24h < 10 THEN 1 ELSE 0 END AS is_new_lt10,
    CASE WHEN p.time = f.first_time AND f.host_age_days >= prm.warmup_days
              AND f.n_hosts_new_24h < 50 THEN 1 ELSE 0 END AS is_new_lt50,
    CASE WHEN p.time = f.first_time AND f.host_age_days >= prm.warmup_days
              AND f.n_hosts_new_24h < 100 THEN 1 ELSE 0 END AS is_new_lt100,
    CASE WHEN p.time = f.first_time AND f.host_age_days >= prm.warmup_days
              AND f.n_hosts_new_24h < 500 THEN 1 ELSE 0 END AS is_new_lt500
FROM proc_clean p
JOIN proc_new_flags f ON f.comp = p.comp AND f.proc = p.proc
CROSS JOIN logon_params prm
