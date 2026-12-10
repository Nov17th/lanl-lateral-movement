-- Step 2 of 4: turn "?" into N/A where the field does not apply to the event type.
--
-- Why: "?" does not always mean missing. Only LogOn events carry an authentication type and a logon type.
-- For every other event (LogOff, TGS, TGT, AuthMap, ScreenLock, ScreenUnlock) the "?" is 100% of rows,
-- so it means "not applicable". Checked on day 1: LogOn has "?" in only 0.07% of rows (real gaps).
--
-- Rule: "?" outside LogOn -> 'N/A'.  "?" inside LogOn stays "?" and is counted as truly missing.

CREATE OR REPLACE VIEW auth_02_na_by_event AS
SELECT time,
       src_user,
       dst_user,
       src_comp,
       dst_comp,
       CASE WHEN auth_type = '?' AND auth_orient <> 'LogOn' THEN 'N/A' ELSE auth_type END AS auth_type,
       CASE WHEN logon_type = '?' AND auth_orient <> 'LogOn' THEN 'N/A' ELSE logon_type END AS logon_type,
       auth_orient,
       outcome,
       day
FROM auth_01_filter_human;
