-- account_first_run: one row per (host, human account), the second the account first started a process on the host.
-- Input view: proc_clean.
--
-- Human accounts only (acct_kind = 'user', U... names): a person who starts using a host they had not used before.
-- Machine and service accounts run processes on their own hosts all the time.
-- Times only, no counts: the process tab ties each first run to the account's own remote logon into the host at the
-- dashboard's clock, without the logons the SOC replay blocked, so nothing that depends on the clock or the replay is
-- stored. A row is known from first_time on (the tab reads first_time <= now).

SELECT
    comp,
    "user",
    min(time) AS first_time
FROM proc_clean
WHERE acct_kind = 'user'
GROUP BY comp, "user"
