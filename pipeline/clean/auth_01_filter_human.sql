-- Step 1 of 4: keep only successful logon events of human accounts.
--
-- Why: lateral movement is a person (or someone using a person's stolen password) moving between hosts.
-- Machine accounts, built-in service accounts and unknown users produce most of the log and would hide
-- the human rhythm we want to learn. Failed logons are kept in raw only; Q2, Q4 and Q6 need successes.
--
-- Dropped (src_user):
--   machine accounts   C123$@DOM1          (name ends in $)
--   built-in accounts  SYSTEM, LOCAL SERVICE, NETWORK SERVICE, ANONYMOUS LOGON
--   unknown user       ?
-- Same definition as HUMAN_OK in checks/lanl_check.py, so counts stay comparable with the earlier reports.

CREATE OR REPLACE VIEW auth_01_filter_human AS
SELECT *
FROM auth_raw
WHERE outcome = 'Success'
  AND NOT (   src_user LIKE '%$@%'
           OR src_user LIKE 'SYSTEM@%'
           OR src_user LIKE 'ANONYMOUS LOGON@%'
           OR src_user LIKE 'LOCAL SERVICE@%'
           OR src_user LIKE 'NETWORK SERVICE@%'
           OR src_user = '?');
