# Alert review checklist

Used to label alerts that are not in the red team labels. Review the C17693 case first, since 243 of the hosts
it touched are unlabelled, then the 30–50 top-scoring false positives from other source hosts. If an alert
covers several logons, review the one that adds most to its score. Terms are in the [glossary](glossary.md).

## Questions

Answer each with Yes, No or No data; No data counts as No when labelling.

Cleaning error (b):

1. Is the alert built on rows that should have been filtered out: a computer account (`$`), a system account,
   `?`, or src_comp equal to dst_comp?

Benign explanation (a):

2. Is logon_type Service or Batch?
3. Does the account log on to many hosts on a regular schedule over many days, including days 31–58 (backup,
   scanning, admin)?
4. Does the destination host get logons from many different users every day?

Signs of an attack (c):

5. Do several new edges start from the same source host within about an hour (V4)? Working hours do not lower
   suspicion: this red team worked mostly in working hours.
6. Does the account use an unusual authentication type, e.g. NTLM when it normally uses Kerberos? NTLM alone
   is not enough.
7. Does a source host that rarely logs on elsewhere start doing so? Look back a few hours before the alert
   (V5): on 6 of its 14 red team days, C17693 logged on elsewhere 18 min to 8 h 45 min before the day's first
   labelled step.
8. Within 10 minutes of the logon, does the destination start a process never seen on it before (proc, Start)?
   Red team 36%, ordinary remote logons 0.6%. A No does not clear the alert.

## Labels

Take the first that applies:

- **(b) Cleaning error**: question 1 is Yes. Note what should have been filtered.
- **(c) Suspicious**: 2 or more Yes in questions 5–8, even if 2–4 also has a Yes. Note the source and
  destination hosts for Q4.
- **(a) Normal but unusual**: anything else. Write the exclusion rule as a column condition (e.g. logon_type =
  Service), or "no reason found" if 2–4 are all No.

The threshold of 2 is provisional.

Record one row per alert: alert ID (user or host, day, hour, score), reviewer, answers 1–8, label, note.

## Agreement

Two reviewers label the same 20 alerts independently. Below 16/20, go through the disagreements, fix the
question or the threshold, and relabel.

Then feed the labels back: (a) as exclusion rules, (b) as cleaning fixes, (c) into Q4 and the report. Rerun
and measure alerts per day and red team recall again.
