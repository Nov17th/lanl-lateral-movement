# Alert review checklist

Used to label alerts that are not in the red team labels. Review the C17693 case first, since the red team labels
miss part of its logons (in the clean layer 141 of its 562 user-host edges have no red team step; the 243 unlabelled
hosts counted in the raw logs include failures and machine accounts), then the 30–50 top-scoring false positives from
other source hosts. If an alert covers several logons, review the one that adds most to its score. Terms are in the [glossary](glossary.md).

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

### Thresholds used

The questions give no numbers; reviews so far (`pipeline/run_review.py`, `analysis/review_evidence.py`) use these. Change
them in one place and rerun.

- Q2: Service or Batch is at least 50% of the user's remote logons in that hour.
- Q3: remote logons on at least 20 of the 28 days 31–58, with a median of at least 5 hosts per such day.
- Q4: the destination gets a median of at least 10 distinct users per day over days 1–58 (0 when idle).
- Q5: at least 3 edges that start on the source host in the same clock hour for the first time ever, for users seen before that
  day (a new account makes every edge new).
- Q6: NTLM share in that hour at least 0.2 while it was below 0.05 on the days before; No data without history.
- Q7: the source host made remote logons on at most 1 of the 7 previous days; No data if the host is first seen that day.
- Q8: a process never started on the destination before starts within 10 minutes after any of the user's logons to it in that
  hour; No data if proc has no row of the destination before that day.

Q3 and Q4 look at days after the alert, so they explain a false alarm but cannot be used as a rule that runs on day d.

## Agreement

Two reviewers label the same 20 alerts independently. Below 16/20, go through the disagreements, fix the
question or the threshold, and relabel.

Then feed the labels back: (a) as exclusion rules, (b) as cleaning fixes, (c) into Q4 and the report. Rerun
and measure alerts per day and red team recall again.
