-- Step 2 of 5 (all days): missing cells per column and time that does not match the day.
--
-- Why: "?" does not always mean missing (auth_type and logon_type are "?" where the field does not apply, see
-- pipeline/clean/auth_02_na_by_event.sql), so every column of every source is counted three ways: NULL, the
-- marker "?", and an empty or blank string. Numeric columns can only be NULL. Whether a "?" is a real gap is decided
-- later (step 4 counts the real gaps in auth: "?" on LogOn rows).
-- Second table: the day of a row is stored in the folder name day=N and must agree with `time` (seconds from 1):
-- day = floor((time - 1) / 86400) + 1. Rows where it does not are counted per source.
-- Generated column by column (one scan each, Parquet reads only that column).
-- Input views: auth_raw, flows_raw, dns_raw, proc_raw, redteam_raw.

CREATE OR REPLACE TABLE missing_by_column AS
SELECT 'auth' AS source, 'time' AS column_name, count(*) AS rows, count(*) FILTER (WHERE time IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM auth_raw
UNION ALL
SELECT 'auth', 'src_user', count(*), count(*) FILTER (WHERE src_user IS NULL), count(*) FILTER (WHERE src_user = '?'), count(*) FILTER (WHERE trim(src_user) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'dst_user', count(*), count(*) FILTER (WHERE dst_user IS NULL), count(*) FILTER (WHERE dst_user = '?'), count(*) FILTER (WHERE trim(dst_user) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'src_comp', count(*), count(*) FILTER (WHERE src_comp IS NULL), count(*) FILTER (WHERE src_comp = '?'), count(*) FILTER (WHERE trim(src_comp) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'dst_comp', count(*), count(*) FILTER (WHERE dst_comp IS NULL), count(*) FILTER (WHERE dst_comp = '?'), count(*) FILTER (WHERE trim(dst_comp) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'auth_type', count(*), count(*) FILTER (WHERE auth_type IS NULL), count(*) FILTER (WHERE auth_type = '?'), count(*) FILTER (WHERE trim(auth_type) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'logon_type', count(*), count(*) FILTER (WHERE logon_type IS NULL), count(*) FILTER (WHERE logon_type = '?'), count(*) FILTER (WHERE trim(logon_type) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'auth_orient', count(*), count(*) FILTER (WHERE auth_orient IS NULL), count(*) FILTER (WHERE auth_orient = '?'), count(*) FILTER (WHERE trim(auth_orient) = '') FROM auth_raw
UNION ALL
SELECT 'auth', 'outcome', count(*), count(*) FILTER (WHERE outcome IS NULL), count(*) FILTER (WHERE outcome = '?'), count(*) FILTER (WHERE trim(outcome) = '') FROM auth_raw
UNION ALL
SELECT 'flows' AS source, 'time' AS column_name, count(*) AS rows, count(*) FILTER (WHERE time IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM flows_raw
UNION ALL
SELECT 'flows' AS source, 'duration' AS column_name, count(*) AS rows, count(*) FILTER (WHERE duration IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM flows_raw
UNION ALL
SELECT 'flows', 'src_comp', count(*), count(*) FILTER (WHERE src_comp IS NULL), count(*) FILTER (WHERE src_comp = '?'), count(*) FILTER (WHERE trim(src_comp) = '') FROM flows_raw
UNION ALL
SELECT 'flows', 'src_port', count(*), count(*) FILTER (WHERE src_port IS NULL), count(*) FILTER (WHERE src_port = '?'), count(*) FILTER (WHERE trim(src_port) = '') FROM flows_raw
UNION ALL
SELECT 'flows', 'dst_comp', count(*), count(*) FILTER (WHERE dst_comp IS NULL), count(*) FILTER (WHERE dst_comp = '?'), count(*) FILTER (WHERE trim(dst_comp) = '') FROM flows_raw
UNION ALL
SELECT 'flows', 'dst_port', count(*), count(*) FILTER (WHERE dst_port IS NULL), count(*) FILTER (WHERE dst_port = '?'), count(*) FILTER (WHERE trim(dst_port) = '') FROM flows_raw
UNION ALL
SELECT 'flows' AS source, 'protocol' AS column_name, count(*) AS rows, count(*) FILTER (WHERE protocol IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM flows_raw
UNION ALL
SELECT 'flows' AS source, 'packets' AS column_name, count(*) AS rows, count(*) FILTER (WHERE packets IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM flows_raw
UNION ALL
SELECT 'flows' AS source, 'bytes' AS column_name, count(*) AS rows, count(*) FILTER (WHERE bytes IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM flows_raw
UNION ALL
SELECT 'dns' AS source, 'time' AS column_name, count(*) AS rows, count(*) FILTER (WHERE time IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM dns_raw
UNION ALL
SELECT 'dns', 'src_comp', count(*), count(*) FILTER (WHERE src_comp IS NULL), count(*) FILTER (WHERE src_comp = '?'), count(*) FILTER (WHERE trim(src_comp) = '') FROM dns_raw
UNION ALL
SELECT 'dns', 'resolved_comp', count(*), count(*) FILTER (WHERE resolved_comp IS NULL), count(*) FILTER (WHERE resolved_comp = '?'), count(*) FILTER (WHERE trim(resolved_comp) = '') FROM dns_raw
UNION ALL
SELECT 'proc' AS source, 'time' AS column_name, count(*) AS rows, count(*) FILTER (WHERE time IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM proc_raw
UNION ALL
SELECT 'proc', 'user', count(*), count(*) FILTER (WHERE user IS NULL), count(*) FILTER (WHERE user = '?'), count(*) FILTER (WHERE trim(user) = '') FROM proc_raw
UNION ALL
SELECT 'proc', 'comp', count(*), count(*) FILTER (WHERE comp IS NULL), count(*) FILTER (WHERE comp = '?'), count(*) FILTER (WHERE trim(comp) = '') FROM proc_raw
UNION ALL
SELECT 'proc', 'proc', count(*), count(*) FILTER (WHERE proc IS NULL), count(*) FILTER (WHERE proc = '?'), count(*) FILTER (WHERE trim(proc) = '') FROM proc_raw
UNION ALL
SELECT 'proc', 'start_end', count(*), count(*) FILTER (WHERE start_end IS NULL), count(*) FILTER (WHERE start_end = '?'), count(*) FILTER (WHERE trim(start_end) = '') FROM proc_raw
UNION ALL
SELECT 'redteam' AS source, 'time' AS column_name, count(*) AS rows, count(*) FILTER (WHERE time IS NULL) AS n_null, 0 AS n_question, 0 AS n_empty FROM redteam_raw
UNION ALL
SELECT 'redteam', 'user', count(*), count(*) FILTER (WHERE user IS NULL), count(*) FILTER (WHERE user = '?'), count(*) FILTER (WHERE trim(user) = '') FROM redteam_raw
UNION ALL
SELECT 'redteam', 'src_comp', count(*), count(*) FILTER (WHERE src_comp IS NULL), count(*) FILTER (WHERE src_comp = '?'), count(*) FILTER (WHERE trim(src_comp) = '') FROM redteam_raw
UNION ALL
SELECT 'redteam', 'dst_comp', count(*), count(*) FILTER (WHERE dst_comp IS NULL), count(*) FILTER (WHERE dst_comp = '?'), count(*) FILTER (WHERE trim(dst_comp) = '') FROM redteam_raw
ORDER BY source, column_name;

CREATE OR REPLACE TABLE time_vs_day AS
SELECT 'auth' AS source, count(*) AS rows, count(*) FILTER (WHERE time IS NULL OR CAST(floor((time - 1) / 86400.0) AS BIGINT) + 1 <> day) AS rows_time_outside_day FROM auth_raw
UNION ALL
SELECT 'flows' AS source, count(*) AS rows, count(*) FILTER (WHERE time IS NULL OR CAST(floor((time - 1) / 86400.0) AS BIGINT) + 1 <> day) AS rows_time_outside_day FROM flows_raw
UNION ALL
SELECT 'dns' AS source, count(*) AS rows, count(*) FILTER (WHERE time IS NULL OR CAST(floor((time - 1) / 86400.0) AS BIGINT) + 1 <> day) AS rows_time_outside_day FROM dns_raw
UNION ALL
SELECT 'proc' AS source, count(*) AS rows, count(*) FILTER (WHERE time IS NULL OR CAST(floor((time - 1) / 86400.0) AS BIGINT) + 1 <> day) AS rows_time_outside_day FROM proc_raw
UNION ALL
SELECT 'redteam' AS source, count(*) AS rows, count(*) FILTER (WHERE time IS NULL OR CAST(floor((time - 1) / 86400.0) AS BIGINT) + 1 <> day) AS rows_time_outside_day FROM redteam_raw
ORDER BY source;
