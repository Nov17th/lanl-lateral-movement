# Closed-loop SOC replay

The dashboard simulates a SOC on shift. An alert is investigated, a confirmed attack is contained, and contained
accounts and hosts come back after recovery. The replay plays the 58 days under the analyst's alert budget and
decisions, and records what that SOC did and what its actions changed. Views show the replay at the clock.

Without the loop, two things go wrong:

- Detection is scored on every red team step, including the steps a contained attacker could no longer take.
- Baselines and training windows keep learning from logons already confirmed malicious. Anomaly detectors learn
  "normal" from past data, and attack data left in it makes later attacks look normal (Rubinstein et al. 2009;
  NIST AI 100-2e2025).

## Modes

- **On duty** (`soc.MANUAL`, the default). The person at the dashboard is the analyst. Alerts wait, `awaiting
  decision`, until they decide one: malicious or benign, and on a malicious one which accounts to reset and which
  hosts to isolate. The decision is kept with the clock time and the replay runs again from it. The cut-offs start
  then, with the policy's recovery times, and a red team foothold cut off is lost for good, as below. The logons
  confirmed are those of the alert hour. Nothing uses the labels to decide. An alert nobody decides waits for good.
- **Automatic** (`soc.AUTO`). A simulated team plays the policy below and is always right. Its numbers do not
  depend on who clicked, so V7's sweep, `reports/soc/replay_metrics.csv` and the report use it.

The **SOC** switch under the dashboard's clock (`soc_mode_switch` in `dashboard/app.py`) sets the mode for the
session, and every view reads it with `sr.mode`. The analyst's decisions are kept while the automatic team plays,
and the budget is the same in both.

The red team works from only four source hosts. The automatic team cuts the main one off on day 4, and most of the
attack ends there; on duty, the analyst has to find it.

## Policy

The automatic team's, fixed before looking at results; the analyst on duty decides for themselves. Other values can
be replayed side by side; the sensitivity runs show how much a result depends on a guess, they are not used to pick
the best value.

| Step | Default | Why |
|---|---|---|
| Alerts | V3's two queues: accounts on `score_full` after review, and hosts on the source host the logons come from; 20 a day each, as in V3. None before day 4. A new budget applies to alerts raised after the analyst sets it | What the analyst sees in V3. The budget is set by how many alerts the team can investigate. Days 1-3 are the detectors' warm-up, left out of the team's evaluation too: the data starts on day 1, so "first seen" features are not yet reliable |
| Investigation | Every alert; verdict 1 h after it is raised | The clock moves in hours. Sensitivity run: 4 h |
| Verdict | Malicious when the scope holds a red team logon | The analyst is assumed always right |
| Scope | The logons by the alerted account, or from the alerted host, in the 7 days up to the verdict | Once misuse is confirmed, contain it, then check where else the account signed in (COUNTERSHIFT 01). 7 days is the baselines' window |
| Response | Reset every account and isolate every source host in the logons this verdict newly confirms, unless it was already reset or cleaned after the newest of them | Containment isolates the affected systems and blocks access (CISA 2021). The attacker likely holds other credentials too (joint advisory 2020), so a reset goes with isolating the sources. A logon older than the last clean-up shows a compromise already dealt with |
| Recovery | An account is back 1 h after the reset, with a new password; a host is back 24 h after isolation, cleaned | Recovery returns systems to operation (NIST SP 800-61r3); the times are our assumption. Sensitivity run: hosts back after 72 h |
| Eradication | After recovery the attacker cannot use that account or host again | Simplification, see Limits |
| Feedback | From the verdict on, the confirmed logons leave every baseline and training window | Rubinstein et al. 2009 |

Host alerts come from the account alerts, as in V3's host tab: a host alerts in an hour when an account that logged on
from it (`primary_src_comp`) crosses the account threshold, with the highest such score. Their scope is the logons
from that host.

The hosts reached from a confirmed foothold are not isolated at once: there can be hundreds, and nothing confirms
them yet. They are what V5's "Check in this order" and V6's machine groups help investigate first.

A malicious alert whose logons were all confirmed before starts no new action. Nor does one that finds an older
foothold late: an account or host reset or cleaned after the logons it confirms is not cut off again.

## Effect on the logs

From an action's start, the replay removes from the world:

- during the cut-off (`start_at` to `end_at`): every logon by a reset account, and every logon from or to an isolated
  host;
- from `start_at` on, for good: every red team logon by that account or from that host (eradication).

Alerts are not scored again on the reduced logs. An alert hour that lost every logon of its entity does not fire; the
entity's next hour above the threshold that day can. Rescoring with the feedback is the next step (TV4 for the
z-score, TV6 for the Isolation Forest).

## How it runs

`dashboard/soc_replay.py` replays in the dashboard, in a second or two, whenever the budget changes or the analyst
decides an alert: what follows that moment changes, and everything before stays as it happened. The replay has no
randomness, so replaying from day 1 gives the same past; no state is kept between replays. Each budget schedule and
list of decisions is replayed once and kept in memory. Acting after moving the clock back drops the budget changes
and decisions made later.

The automatic team only ever cuts off red team accounts and red team source hosts, so only logons by such an
account, or from or to such a host, can be blocked. `analysis/soc_inputs.py` writes these logons once (`touch`),
and the replay reads only them. The same script replays every budget and the sensitivity runs, writes their
numbers, and checks the result against a scan of every logon:

```bash
python analysis/soc_inputs.py --out "$LANL_OUT"
```

On duty, the replay reads the logons of an alert hour from `remote_logon`. A cut-off outside the red team's
accounts and hosts also blocks logons that `touch` does not hold; the scorecard counts them with a scan of
`remote_logon`, a few seconds the first time.

The labels are read only by the replay, to play the automatic team's verdict and the attacker's loss of a foothold.
Views see the run through `soc_state`, which shows nothing before the SOC knows it.

## Tables

Times are LANL seconds; a logon is the key (`time`, `src_user`, `src_comp`, `dst_comp`) of `analysis/spread.py`'s
`remote_logon`.

Inputs, under `<LANL_OUT>/analysis/soc/`. They hold host and account IDs, so they stay out of the repo.

- `touch.parquet`: every logon by a red team account, or from or to a red team source host: the four key columns and
  `is_rt` (a red team logon).
- `entity_hours.parquet`: `role` (`src_user`, `src_comp` or `dst_comp`), `entity`, `hour_bin` (`(time - 1) // 3600`)
  and `n`, the logons of that entity-hour, for every entity-hour that holds a logon of `touch`.

A run, in memory (`soc_state.SocRun`):

- `alerts`: `alert_id`, `kind` (`account` or `host`), `entity` (the account, or the source host), `day`, `hour` (the
  alert hour), `raised_at` (end of that hour), `verdict_at`, `verdict` (`malicious` or `benign`).
- `actions`: `action_id`, `alert_id`, `kind` (`reset_account` or `isolate_host`), `target`, `start_at` (the
  verdict), `end_at` (recovery).
- `eradicated`: the four key columns and `action_id`: red team logons removed for good. The logons removed during a
  cut-off follow from `actions` and are not listed. Views drop both and never show them.
- `confirmed`: the four key columns, `alert_id` and `confirmed_at`: logons confirmed malicious.

Numbers of a run (`soc_replay.metrics`, and `reports/soc/replay_metrics.csv` for each budget and sensitivity run):

| Column | Meaning |
|---|---|
| `alerts`, `alerts_open`, `alerts_malicious` | Alerts raised, those nobody has decided, and those found malicious |
| `alerts_per_day_eval`, `alerts_per_day_quiet` | Alerts a day on days 4-30 and 31-58 |
| `first_malicious_at` | Time of the first malicious verdict; empty if none |
| `rt_logons`, `rt_logons_blocked` | Red team logons in `remote_logon`, and those the actions removed |
| `rt_targets`, `rt_targets_reached` | Red team destination hosts, and those still reached |
| `benign_blocked` | Other logons the actions removed: the cost to the business |

## In a view

```python
from dashboard import soc_replay as sr
from dashboard import soc_state as soc

run = sr.current_run(root, st.session_state)  # root: LANL_OUT; None until the inputs exist
run = run or soc.synthetic_run()              # an invented run, while building the view
now = clock.now()

sr.mode(st.session_state)                     # soc.MANUAL, the default, or soc.AUTO: the SOC switch by the clock
sr.budget_now(st.session_state, now)          # V3: the budget in force, for its control
sr.set_budget(st.session_state, now, budget)  # V3: the analyst changes the budget at the clock
soc.alerts_as_of(run, now)                    # raised by now; status awaiting decision or investigating, then
                                              # malicious or benign
sr.suggested_targets(root, alert)             # V3: the policy's cut-offs for an alert, to tick or untick
sr.decide(st.session_state, now, alert, soc.MALICIOUS, targets)  # V3: the analyst's final verdict
sr.scorecard(root, st.session_state, now)     # the analyst against the automatic team, so far
soc.in_force(run, now, soc.ISOLATE_HOST)
logons = soc.drop_blocked(logons, run)        # pandas
soc.register(con, run)                        # DuckDB: ... FROM logons l WHERE NOT ({soc.blocked_sql('l')})
soc.confirmed_as_of(run, now)                 # leave these out of a baseline from now on
sr.sweep(root, until=now)                     # V7: numbers for each budget, so far
```

`alerts_as_of` leaves out the verdict column, so a view cannot show a verdict before `verdict_at`. A run is shared
between sessions: read it, never change it in place.

## Limits

- One attack campaign to replay.
- The attacker does not change course when cut off; steps from footholds nobody has found still happen.
- The red team labels are the only sign of the attacker. They mark known compromise events (Kent 2015), all from the
  red team's four start hosts, so a stolen account's other logons from those hosts are not marked and still happen
  after the account is reset and the host isolated: in one morning, an account the automatic team had reset logged
  on more than a hundred times from the host it had isolated, none of them marked. The replay cannot tell such logons
  from the owners' own use.
- The automatic team is always right and investigates every alert in time.
- On duty, an alert hour does not fire when its entity was cut off the whole hour, or when all its logons are in
  `touch` and were blocked. One whose logons were all blocked through some other account or host still fires.
- Scores are not recomputed after logons are removed (see Effect on the logs).
- The team investigates every alert within the triage time, however many there are. In the first days after the
  warm-up, each day's threshold rests on only one or two past days, and the alerts can far exceed the budget.
  Modelling the team's capacity, with alerts waiting their turn, is a possible next step.

## Sources

- Kent, A. D. (2015). Comprehensive, Multi-Source Cyber-Security Events. Los Alamos National Laboratory.
  <https://doi.org/10.17021/1179829>
- Rubinstein, B. I. P. et al. (2009). ANTIDOTE: understanding and defending against poisoning of anomaly detectors.
  IMC 2009. <https://doi.org/10.1145/1639562.1639592>
- NIST AI 100-2e2025. Adversarial Machine Learning: A Taxonomy and Terminology of Attacks and Mitigations.
  <https://doi.org/10.6028/NIST.AI.100-2e2025>
- NIST SP 800-61r3 (2025). Incident Response Recommendations and Considerations for Cybersecurity Risk Management:
  A CSF 2.0 Community Profile.
- CISA (2021). Federal Government Cybersecurity Incident and Vulnerability Response Playbooks.
  <https://www.cisa.gov/sites/default/files/2024-08/Federal_Government_Cybersecurity_Incident_and_Vulnerability_Response_Playbooks_508C.pdf>
- Joint cybersecurity advisory (2020). Technical Approaches to Uncovering and Remediating Malicious Activity.
  <https://www.cyber.gc.ca/en/news-events/joint-cybersecurity-advisory>
- COUNTERSHIFT 01: Defend at Machine Speed (2026), published on ic3.gov. <https://www.ic3.gov/CSA/2026/261208.pdf>
