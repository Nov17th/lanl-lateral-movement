-- Clean proc: one row per process Start, with the kind of account that started it.
-- Input view: proc_raw (time, "user", comp, proc, start_end, day), the converted raw proc.
--
-- Start only: End exists for 90M of 336M starts, so process duration is not used.
-- Every account kind is kept (machine C...$, user U..., LOCAL/NETWORK SERVICE, SYSTEM): only ~10% of the processes
-- after a red team logon run under the account that logged on, so filtering by account would lose the rest.
-- Nothing else is dropped: proc has no '?', NULL or exact duplicate (pipeline/run_clean_proc.py checks this).
-- SYSTEM appears only on End rows but keeps its branch so other data is still classified; 'other' must stay 0.
--
-- Portable SQL: also runs on Spark SQL with spark.sql.ansi.enabled=true and
-- spark.sql.ansi.doubleQuotedIdentifiers=true. Sort order and file layout are set by the runner.

SELECT
    time,
    comp,
    "user",
    proc,
    CASE
        WHEN "user" LIKE 'C%$@%'             THEN 'machine'
        WHEN "user" LIKE 'U%@%'              THEN 'user'
        WHEN "user" LIKE 'LOCAL SERVICE@%'
          OR "user" LIKE 'NETWORK SERVICE@%'
          OR "user" LIKE 'SYSTEM@%'          THEN 'service'
        ELSE 'other'
    END AS acct_kind,
    day
FROM proc_raw
WHERE start_end = 'Start'
