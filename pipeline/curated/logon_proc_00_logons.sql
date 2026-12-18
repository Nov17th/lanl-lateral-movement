-- Step 0: one row per successful remote LogOn by a human account.
-- Input view: auth_clean = <LANL_OUT>/clean/auth (pipeline/run_clean_auth.py: successful events of human
-- accounts, truncated auth types merged, exact duplicates dropped).

SELECT time, src_user, src_comp, dst_comp, auth_type, logon_type, day
FROM auth_clean
WHERE auth_orient = 'LogOn'
  AND src_comp <> dst_comp
