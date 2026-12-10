-- Step 2 of 4: turn "?" into N/A where the field does not apply to the event type.
--
-- Why: "?" does not always mean missing. Checked on all 58 days of raw auth:
--   auth_type  is "?" on 100% of LogOff, TGS, TGT, AuthMap, ScreenLock and ScreenUnlock rows ("not applicable").
--   logon_type is "?" on 100% of TGS, TGT, AuthMap, ScreenLock and ScreenUnlock rows, and on 0% of LogOff rows
--              (LogOff carries a logon type, so this rule changes nothing there).
--   On LogOn rows "?" is rare: 90,616 of 468,170,253 rows (0.019%), real gaps.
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
