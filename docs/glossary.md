# Glossary

Security and LANL terms used in this project. Q1–Q8 and V1–V9 are the questions and views in the report.

## Attack

- **Lateral movement** ([TA0008](https://attack.mitre.org/tactics/TA0008/)): moving from one compromised host
  to others inside the network. Each red team event is one step.
- **Red team**: the people who played the attacker. 749 events on 18 days from 4 source hosts; C17693, the
  main source host, accounts for 701.
- **Valid Accounts** ([T1078](https://attack.mitre.org/techniques/T1078/)): logging on with real, stolen
  credentials, so failed logons do not reveal it.
- **Remote Services** ([T1021](https://attack.mitre.org/techniques/T1021/)): logging on to other hosts over
  SMB (ports 445, 139), RDP and similar services.
- **Pass the Hash** ([T1550.002](https://attack.mitre.org/techniques/T1550/002/)): authenticating with a
  stolen password hash over NTLM. Consistent with NTLM on all 735 red team steps found in auth.

## Authentication (auth)

- **Remote logon**: src_comp differs from dst_comp.
- **Computer account**: the host's own account; its name ends in `$` (C123$@DOM1). Together with system
  accounts (SYSTEM, LOCAL SERVICE, NETWORK SERVICE, ANONYMOUS LOGON) and user `?` they make up 67.5% of auth
  events; the `HUMAN_OK` filter in `checks/lanl_check.py` removes them and keeps only Success.
- **NTLM**: older challenge–response protocol based on the password hash;
  MICROSOFT_AUTHENTICATION_PACKAGE_V1_0 (MSV1_0) is the same family. Used by all 735 red team steps found in
  auth, against 3% of human successful auth events (all event types). These counts use the value `NTLM` only.
- **Kerberos**: the default protocol in a domain. TGT is the ticket the domain controller issues at logon; a
  TGS event is a request for a service ticket to reach a host or service. Both appear in auth_orient.
- **Negotiate**: uses Kerberos, falls back to NTLM.
- **logon_type**: the Windows logon type, e.g. Network (from another host), Interactive (at the keyboard),
  RemoteInteractive (RDP), Service and Batch (services and scheduled tasks, usually not people), Unlock.
- **auth_orient**: LogOn, LogOff, TGT, TGS, AuthMap, ScreenLock, ScreenUnlock. Authentication-type features
  use LogOn rows only.
- **outcome**: failures are only recorded for users with at least one success.
- **`?`**: missing or invalid. In auth_type it means "not applicable" outside LogOn; on LogOn it is truly
  missing (0.02%).

## Other sources

- **time, day**: seconds from epoch 1, real dates undisclosed; day 1–58 is derived from time.
- **flows**: complete on days 1–15, about 1/6 of that on days 16–23, almost none from day 24. Well-known ports
  are kept (445, 139, 135, 80, 443, 22), other ports are anonymised (N…).
- **SMB/RPC fan-out**: number of distinct hosts a host connects to over ports 445, 139 (SMB) or 135 (RPC) in a
  day. Used in Q5.
- **dns**: sparse on days 1–26 (about 5% of the later volume); used only to assess coverage (Q7, V8).
- **proc**: process Start and End events, process names anonymised (P123). Only Start is used: 336 million
  Start rows vs 90 million End rows.
- **New process on a host**: the first time a process appears on that host. Share of logons followed within 10
  minutes by a new process on the destination: red team 36%, ordinary remote logons 0.6%.
- **redteam**: auth events labelled as red team (time, user, source host, destination host). Ground truth for
  Q4 and Q6.

## Detection

- **SOC analyst**: the person who triages alerts; the dashboard's user.
- **Triage**: a quick first look to decide whether an alert is worth investigating.
- **Alert fatigue**: with too many false positives, analysts miss the real alerts. Q6 counts alerts per day
  for this reason.
- **Edge, new edge**: a user–host pair with at least one remote logon; a new edge is its first remote logon.
  29.6% of red team steps are new edges vs 0.07% of human successful auth events (D6, counted over all
  auth event types).
- **Burn-in**: the first 3 days, skipped when counting new edges because at the start every edge is new.
- **UEBA**: comparing each account or host with its own history. Q2 and Q3 score this way.
- **Incomplete labels**: the labels miss part of the attack (in the raw logs C17693 touched 534 hosts, 291 of them labelled; in the clean layer 395 hosts, 290 with a labelled step),
  so precision against the labels is a lower bound. See the [review checklist](review_checklist.md).
- **NTLM bias**: a model can score well just by learning that NTLM means attack. Q6 also reports results
  without NTLM features and compares against the rule "new edge + NTLM".
- **Spread tree**: the logon graph from a suspected account or host, following only later edges (Q4, V5).

## Sources

- [LANL dataset page](https://csr.lanl.gov/data/cyber1/): fields and conventions of each file
- [Microsoft: Event 4624](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/event-4624): logon types, authentication packages
- [Microsoft: NTLM user authentication](https://learn.microsoft.com/en-us/troubleshoot/windows-server/windows-security/ntlm-user-authentication)
- [Microsoft: Kerberos for the Busy Admin](https://learn.microsoft.com/en-nz/archive/blogs/askds/kerberos-for-the-busy-admin)
- Figures: [`reports/data_check/`](../reports/data_check/)