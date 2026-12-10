-- analysis/sql/00_views_source.sql
-- Source abstraction views for TV4 feature engineering (b2).
-- Aligned with TV3's docs/data_dictionary.md:
--   - v_auth_success_remote reads cleaned human Success logons from TV3's clean/auth (or raw fallback).
--   - v_auth_fail_remote reads human Fail logons from raw/auth (since clean/auth keeps Success only).
-- Placeholders substituted by analysis/run_features.py:
--   {SUCCESS_AUTH_GLOB}, {RAW_AUTH_GLOB}, {MAX_DAY}

CREATE OR REPLACE VIEW v_auth_success_remote AS
SELECT
    CAST(time AS BIGINT) AS time,
    CAST(day AS INTEGER) AS day,
    CAST(FLOOR(((CAST(time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) AS hour_of_day,
    CAST(FLOOR((CAST(time AS BIGINT) - 1) / 3600) AS INTEGER) AS hour_bin,
    src_user AS user_id,
    src_comp,
    dst_comp,
    CASE
        WHEN auth_type LIKE 'MICROSOFT_AUTHENTICA%' THEN 'MICROSOFT_AUTHENTICATION_PACKAGE_V1_0'
        WHEN auth_type = '?' THEN 'MISSING'
        ELSE auth_type
    END AS auth_type_clean,
    CASE
        WHEN logon_type = '?' THEN 'MISSING'
        ELSE logon_type
    END AS logon_type_clean
FROM read_parquet('{SUCCESS_AUTH_GLOB}', hive_partitioning = true)
WHERE CAST(day AS INTEGER) <= {MAX_DAY}
  AND auth_orient = 'LogOn'
  AND outcome = 'Success'
  AND src_comp <> dst_comp
  AND NOT (
      src_user LIKE '%$@%'
      OR src_user LIKE 'SYSTEM@%'
      OR src_user LIKE 'ANONYMOUS LOGON@%'
      OR src_user LIKE 'LOCAL SERVICE@%'
      OR src_user LIKE 'NETWORK SERVICE@%'
      OR src_user = '?'
  );

CREATE OR REPLACE VIEW v_auth_fail_remote AS
SELECT
    CAST(day AS INTEGER) AS day,
    CAST(FLOOR(((CAST(time AS BIGINT) - 1) % 86400) / 3600) AS INTEGER) AS hour_of_day,
    src_user AS user_id
FROM read_parquet('{RAW_AUTH_GLOB}', hive_partitioning = true)
WHERE CAST(day AS INTEGER) <= {MAX_DAY}
  AND auth_orient = 'LogOn'
  AND outcome = 'Fail'
  AND src_comp <> dst_comp
  AND NOT (
      src_user LIKE '%$@%'
      OR src_user LIKE 'SYSTEM@%'
      OR src_user LIKE 'ANONYMOUS LOGON@%'
      OR src_user LIKE 'LOCAL SERVICE@%'
      OR src_user LIKE 'NETWORK SERVICE@%'
      OR src_user = '?'
  );
