-- Step 3 of 4: repair authentication types that the source log cut short.
--
-- Why: the source log truncates long names, so MICROSOFT_AUTHENTICATION_PACKAGE_V1_0 appears under 18 spellings
-- across the 58 days (..._PACKAGE_V1_, ..._PACKAGE, ..._PACKA, ..._PAC, ..._AUTHENTICA and so on). They are one
-- type counted as many.
--
-- Rule A: a value starting with "MICROSOFT_" that is a prefix of the full name becomes the full name.
--         It is NOT merged into NTLM: the glossary notes the two are the same family, but the project's NTLM
--         figures count the value 'NTLM' only, and we keep them comparable.
-- Rule B: a value cut down to a single character (only 'N' exists, 1 row in 332 million) cannot be traced back to
--         its type, so it becomes '?', the same marker as other truly missing LogOn values.

CREATE OR REPLACE VIEW auth_03_merge_auth_type AS
SELECT time,
       src_user,
       dst_user,
       src_comp,
       dst_comp,
       CASE
           WHEN auth_type LIKE 'MICROSOFT\_%' ESCAPE '\'
            AND substr('MICROSOFT_AUTHENTICATION_PACKAGE_V1_0', 1, length(auth_type)) = auth_type
           THEN 'MICROSOFT_AUTHENTICATION_PACKAGE_V1_0'
           WHEN length(auth_type) = 1 AND auth_type <> '?'
           THEN '?'
           ELSE auth_type
       END AS auth_type,
       logon_type,
       auth_orient,
       outcome,
       day
FROM auth_02_na_by_event;
