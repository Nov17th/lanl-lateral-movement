-- Step 4 of 5 (all days): auth before and after cleaning, the pair of pictures for V8.
--
-- Why: V8 shows what cleaning changed so a reader can judge whether the clean layer can be trusted.
-- Two tables:
--   auth_before_after_by_day  per day: rows raw and clean; LogOn rows raw and clean; LogOn rows with a real gap.
--       A real gap = a LogOn row with "?" in auth_type or logon_type (same definition as run_clean_auth.py).
--       Clean keeps only successful logons of human accounts, so "rows clean" is much smaller than "rows raw" by
--       design (67.5% of raw events are machine or built-in accounts, failures are kept in raw only).
--   auth_type_before_after    per spelling of auth_type: rows raw and rows clean. The source log cuts long names, so
--       one type shows under several spellings in raw (18 for MICROSOFT_AUTHENTICATION_PACKAGE_V1_0).
-- Input views: auth_raw, auth_clean (clean layer).

CREATE OR REPLACE TABLE auth_before_after_by_day AS
WITH r AS (
    SELECT day, count(*) AS rows_raw,
           count(*) FILTER (WHERE auth_orient = 'LogOn') AS logon_raw,
           count(*) FILTER (WHERE auth_orient = 'LogOn' AND (auth_type = '?' OR logon_type = '?')) AS logon_missing_raw
    FROM auth_raw GROUP BY day
),
c AS (
    SELECT day, count(*) AS rows_clean,
           count(*) FILTER (WHERE auth_orient = 'LogOn') AS logon_clean,
           count(*) FILTER (WHERE auth_orient = 'LogOn' AND (auth_type = '?' OR logon_type = '?')) AS logon_missing_clean
    FROM auth_clean GROUP BY day
)
SELECT d.day,
       coalesce(r.rows_raw, 0) AS rows_raw, coalesce(c.rows_clean, 0) AS rows_clean,
       coalesce(r.logon_raw, 0) AS logon_raw, coalesce(c.logon_clean, 0) AS logon_clean,
       coalesce(r.logon_missing_raw, 0) AS logon_missing_raw, coalesce(c.logon_missing_clean, 0) AS logon_missing_clean
FROM auth_days d
LEFT JOIN r ON r.day = d.day
LEFT JOIN c ON c.day = d.day
ORDER BY d.day;

CREATE OR REPLACE TABLE auth_type_before_after AS
WITH r AS (SELECT auth_type, count(*) AS rows_raw FROM auth_raw GROUP BY auth_type),
     c AS (SELECT auth_type, count(*) AS rows_clean FROM auth_clean GROUP BY auth_type)
SELECT coalesce(r.auth_type, c.auth_type) AS auth_type,
       coalesce(r.rows_raw, 0) AS rows_raw,
       coalesce(c.rows_clean, 0) AS rows_clean
FROM r FULL OUTER JOIN c ON r.auth_type = c.auth_type
ORDER BY rows_raw DESC, auth_type;
